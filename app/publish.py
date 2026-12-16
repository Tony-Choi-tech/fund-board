"""웹에 올릴 폴더를 만든다: 공고를 모으고, 화면 파일과 잠근 공고 자료(data.bin)를 한곳에 둔다.

공고 자료는 WEB_KEY로 잠근다. 그 열쇠가 붙은 초대 주소로 들어온 사람만 브라우저에서 풀어 볼 수 있다.

GitHub가 정해진 시간에 실행한다. 회사 조건과 표시는 이 자료에 없다. 보는 사람의 브라우저에만 있다.
쓰는 법: python -m app.publish <DB 파일> <만들 폴더>
"""
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import time
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .collect import collect, now
from .server import TIMES
from .match import ALSO, REGIONS, TRADES
from .sources import LINKS, SOURCES
from .store import items, open_db, source_status

WEB = Path(__file__).parent.parent / 'web'
PUBLIC = [s for s in SOURCES if not s.private]
FIELDS = ('id', 'source', 'org', 'title', 'url', 'kind', 'due_type', 'due', 'start', 'posted', 'region', 'target', 'summary',
          'prev_due', 'first_seen', 'also', 'old')


def data(path):
    with closing(open_db(path)) as db:
        if extra := {r[0] for r in db.execute('SELECT DISTINCT source FROM item')} - {s.id for s in PUBLIC} - {'hand'}:
            raise ValueError(f'공개하지 않는 출처가 섞여 있음: {", ".join(sorted(extra))}')
        found, runs = items(db, now(), 0), source_status(db)
        first = dict(db.execute('SELECT source, MIN(first_seen) FROM item GROUP BY source').fetchall())
    out = []
    for i in found:
        out.append({**{k: i[k] for k in FIELDS}, 'fresh': i['first_seen'] != first[i['source']]})
        if i['source'] == 'bizinfo':  # 이용 조건이 '변경 금지'라 줄인 설명은 싣지 않는다
            out[-1]['summary'] = ''
    return {
        'items': out,
        'rules': {'regions': REGIONS, 'trades': TRADES, 'also': ALSO},
        'status': {
            'times': TIMES,
            'last': max((r['last_ok'] for r in runs.values() if r['last_ok']), default=None),
            'version': hashlib.sha256(b''.join(f.read_bytes() for f in sorted(WEB.rglob('*.*')))).hexdigest()[:12],
            'sources': [{'id': s.id, 'name': s.name, 'home': s.home, **runs.get(s.id, {'ok': None, 'error': ''})} for s in PUBLIC],
            'links': [{'name': n, 'url': u, 'why': w} for n, u, w in LINKS + [(s.name, s.home, s.private) for s in SOURCES if s.private]]}}


def lock(key):
    if not re.fullmatch(r'[\w-]{43}', key, re.A):  # 32바이트를 주소에 쓸 수 있는 글자로 적은 것
        raise ValueError('WEB_KEY가 없거나 올바르지 않음. 잠그지 않은 공고는 올리지 않음')
    return AESGCM(base64.urlsafe_b64decode(key + '='))


def token_from(env, name, tail=''):
    """웹 화면이 GitHub에 부탁할 때 쓸 것. 저장소 하나만 고른 토큰만 받는다. 없으면 그 기능을 숨긴다."""
    repo, token = env.get('GITHUB_REPOSITORY', ''), env.get(name, '').strip()
    if not token or not repo:
        return None
    if not re.fullmatch(r'github_pat_\w{20,}', token):  # 옛 방식 토큰(ghp_)은 계정 전체에 닿을 수 있어 싣지 않는다
        raise ValueError(f'{name}은 저장소 하나만 고른 fine-grained 토큰이어야 함')
    return {'repo': repo + tail, 'token': token}


def run_from(env):
    """'지금 수집' 단추: 이 저장소의 실행을 누른다."""
    return token_from(env, 'RUN_TOKEN')


def marks_from(env):
    """함께 쓰는 표시: 공개 저장소에 두면 안 되므로 이름 끝에 -marks가 붙은 비공개 저장소에 둔다."""
    return token_from(env, 'MARK_TOKEN', '-marks')


def build(path, out, key, run=None, marks=None):
    box, made = lock(key), data(path)
    made['status'].update(run=run, marks=marks)  # 공고와 함께 잠근다. 초대 주소가 있는 사람만 꺼낼 수 있다
    if not made['items']:
        raise ValueError('공고가 하나도 없음. 먼저 올린 화면을 그대로 둠')
    shutil.copytree(WEB, out, dirs_exist_ok=True)
    page = (WEB / 'index.html').read_text('utf-8')
    (out / 'index.html').write_text(page.replace('<body data-view="hike">', '<body data-view="hike" data-web>').replace(
        '<title>', '<meta name="robots" content="noindex">\n<title>'), 'utf-8')
    once = os.urandom(12)
    (out / 'data.bin').write_bytes(once + box.encrypt(once, gzip.compress(json.dumps(made, ensure_ascii=False).encode()), None))
    return made


def main():
    path, out = map(Path, sys.argv[1:3])
    key = os.environ.get('WEB_KEY', '').strip()
    lock(key)  # 열쇠가 없으면 모으기 전에 멈춘다
    run, marks = run_from(os.environ), marks_from(os.environ)
    path.parent.mkdir(parents=True, exist_ok=True)
    if failed := collect(path, [s.id for s in PUBLIC])['failed']:  # GitHub 서버에서는 국내 사이트가 잠깐씩 막힌다. 그곳만 한 번 더 연다
        time.sleep(30)
        collect(path, failed)
    made = build(path, out, key, run, marks)
    print(f"공고 {len(made['items'])}건")
    for s in made['status']['sources']:
        print(f"{s['name']}: {'정상' if s['ok'] else s['error']}")


if __name__ == '__main__':
    main()
