"""출처를 하나씩 모은다. 한 곳이 실패해도 나머지는 계속한다."""
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from datetime import date, datetime, timedelta
from urllib.error import HTTPError, URLError

from .dates import due_in
from .fetch import api_key, fetch
from .sources import BY_HAND, KST, SOURCES, labelled
from .store import log_run, open_db, save, source_status

_busy = threading.Lock()
NEEDS_KEY = '인증키 필요'
_DOC = '공고문: '  # 공고문을 이미 읽었다는 표시를 겸한다


def now():
    return datetime.now(KST).strftime('%Y-%m-%dT%H:%M')


def collecting():
    return _busy.locked()


def read_list(source, key, today):
    """(읽은 글, 도중에 난 오류). 뒤쪽에서 실패해도 앞에서 읽은 글은 살린다."""
    if source.needs_key and not key:
        raise ValueError(NEEDS_KEY)
    found, error = [], None
    fill = {'{key}': key, '{from}': f'{today - timedelta(days=60)}', '{to}': f'{today}', '{year}': f'{today.year}', '{next}': f'{today.year + 1}'}
    for url in source.urls:
        full = url
        for name, value in fill.items():
            full = full.replace(name, value)
        try:
            got = source.parse(source, fetch(full), url, today)
        except Exception as e:
            if not found:
                raise
            error = e
            break
        found += got
        if not got and source.needs_key:  # API는 빈 쪽 뒤에 더 없으니 호출을 아낀다
            break
    return [i for i in found if i.url.startswith(('https://', 'http://')) and i.title], error


def _read(source, key, today, seen):
    found, error = read_list(source, key, today)
    _read_docs(found, seen, today)
    return found, error


def _read_docs(found, seen, today):
    """목록에 마감일이 없는 글은 공고문에서 찾는다. 한 번 읽은 글은 다시 열지 않는다."""
    for i in found:
        if i.due_type != 'unknown' or not i.docs:
            continue
        if i.url in seen:
            i.due_type, i.start, i.due, i.due_text = seen[i.url]
            continue
        try:
            kind, i.start, i.due, line = due_in([labelled(fetch(u)) for u in i.docs], date.fromisoformat(i.posted) if i.posted else today)
        except Exception:  # 다음에 모을 때 다시 연다
            continue
        i.due_type, i.due_text = kind, (_DOC + (line or '접수 기간을 찾지 못함'))[:200]


def _why(error, key):
    if isinstance(error, HTTPError):
        if error.code == 403 and '//apis.data.go.kr/' in error.url:
            return '활용신청이 아직 안 되었거나 인증키가 다름'
        return f'사이트가 {error.code} 오류를 돌려줌'
    if isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError):
        return '응답이 늦어 끊음'
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return '접속되지 않음'
    text = f'{error}' if isinstance(error, ValueError) else f'읽는 중 오류: {error}'
    return (text.replace(key, '(인증키)') if key else text)[:200]


def stale(db, at, fresh, retry):
    """다시 모을 출처. 성공한 곳은 fresh분, 실패한 곳은 retry분이 지나야 다시 연다."""
    ago = lambda minutes: (datetime.fromisoformat(at) - timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M')
    runs, out = source_status(db), set()
    for s in SOURCES:
        r = runs.get(s.id)
        if r and r['error'] == NEEDS_KEY:
            due = bool(s.needs_key and api_key(s.needs_key))
        else:
            due = not r or r['at'] <= ago(fresh if r['ok'] else retry)
        if due:
            out.add(s.id)
    return out


def collect(path, only=None):
    """모두, 또는 only에 든 출처만 모은다. 이미 모으는 중이면 None."""
    if not _busy.acquire(blocking=False):
        return None
    try:
        today, new, failed = datetime.now(KST).date(), 0, []
        sources = [s for s in SOURCES if only is None or s.id in only]
        keys = {s.id: api_key(s.needs_key) if s.needs_key else '' for s in sources}
        with closing(open_db(path)) as db, ThreadPoolExecutor(8) as pool:
            before = source_status(db)
            new += save(db, BY_HAND, now())
            seen = {r['url']: (r['due_type'], r['start'], r['due'], r['due_text'])
                    for r in db.execute('SELECT * FROM item WHERE due_text LIKE ?', (_DOC + '%',))}
            jobs = {pool.submit(_read, s, keys[s.id], today, seen): s for s in sources}
            for job in as_completed(jobs):
                s = jobs[job]
                try:
                    got, error = job.result()
                    if not got and not s.may_be_empty and before.get(s.id, {}).get('last_count'):
                        raise ValueError('글이 하나도 없음. 화면이 바뀐 것으로 보임')
                    new += save(db, got, now())
                    if error:
                        failed.append(s.id)
                    log_run(db, s.id, now(), not error, len(got), f'일부만 읽음: {_why(error, keys[s.id])}' if error else '')
                except Exception as e:  # 출처 하나의 문제로 전체를 멈추지 않는다
                    failed.append(s.id)
                    log_run(db, s.id, now(), False, 0, _why(e, keys[s.id]))
        return {'new': new, 'failed': failed}
    finally:
        _busy.release()
