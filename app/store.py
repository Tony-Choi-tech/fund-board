"""모은 글, 회사, 회사마다의 표시를 SQLite 파일 하나에 담는다."""
import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from .dates import title_key
from .match import check_company

FACTS = ('my_due', 'my_kind')  # 공고의 사실을 바로잡은 것이라 모든 회사가 함께 쓴다. 회사 번호 0으로 담는다
MARKS = ('star', 'applied', 'hidden', 'memo', 'my_due', 'my_kind')

SCHEMA = """
CREATE TABLE IF NOT EXISTS item (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, org TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL,
  kind TEXT NOT NULL, due_type TEXT NOT NULL, due TEXT, due_text TEXT, start TEXT, posted TEXT,
  region TEXT, target TEXT, summary TEXT, key TEXT NOT NULL,
  prev_due TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  UNIQUE (source, url));
CREATE TABLE IF NOT EXISTS company (id INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS company_mark (
  company INTEGER NOT NULL, item_id INTEGER NOT NULL REFERENCES item(id),
  star INTEGER DEFAULT 0, applied INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0,
  memo TEXT DEFAULT '', my_due TEXT DEFAULT '', my_kind TEXT DEFAULT '',
  PRIMARY KEY (company, item_id));
CREATE TABLE IF NOT EXISTS run (source TEXT, at TEXT, ok INTEGER, count INTEGER, error TEXT);
CREATE INDEX IF NOT EXISTS run_source ON run (source, at);
"""


@dataclass
class Item:
    source: str
    org: str
    title: str
    url: str
    kind: str       # invest, gov, event, news
    due_type: str   # date, quick, always, unknown, none
    due: str | None = None
    due_text: str = ''
    start: str | None = None
    posted: str | None = None
    region: str = ''
    target: str = ''
    summary: str = ''
    docs = ()       # 공고문 주소. 마감일을 읽을 때만 쓰고 저장하지 않는다
    paper = ()      # 요약할 때만 여는 공고문 파일 주소. 저장하지 않는다


def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    prepare(db)
    return db


def prepare(db):
    db.executescript(SCHEMA)
    if db.execute('SELECT 1 FROM company').fetchone() and not _has_old_marks(db):
        return
    with db:
        db.execute('BEGIN IMMEDIATE')  # 요청 여러 개가 한꺼번에 처음 열어도 한 번만 하게 함
        if not db.execute('SELECT 1 FROM company').fetchone():
            _put_company(db, {'name': '우리 회사'})
        if _has_old_marks(db):  # 회사가 하나뿐이던 때의 표시는 첫 회사의 것이다
            first = companies(db)[0]['id']
            db.execute('INSERT INTO company_mark SELECT ?, item_id, star, applied, hidden, memo, \'\', \'\' FROM mark', (first,))
            db.execute('INSERT INTO company_mark SELECT 0, item_id, 0, 0, 0, \'\', my_due, my_kind FROM mark')
            db.execute('ALTER TABLE mark RENAME TO mark_old')


def _has_old_marks(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mark'").fetchone()


def companies(db):
    return [{'id': r['id'], **json.loads(r['profile'])} for r in db.execute('SELECT * FROM company ORDER BY id')]


def _put_company(db, data):
    return db.execute('INSERT INTO company (profile) VALUES (?)', (json.dumps(check_company(data), ensure_ascii=False),)).lastrowid


def save_company(db, data, company=None):
    """새로 넣거나 고치고 번호를 돌려준다."""
    with db:
        if company is None:
            return _put_company(db, data)
        profile = json.dumps(check_company(data), ensure_ascii=False)
        if not db.execute('UPDATE company SET profile=? WHERE id=?', (profile, company)).rowcount:
            raise KeyError(company)
    return company


def drop_company(db, company):
    with db:
        db.execute('BEGIN IMMEDIATE')
        left = [c['id'] for c in companies(db)]
        if company not in left:
            raise KeyError(company)
        if len(left) == 1:
            raise ValueError('마지막 회사는 지울 수 없음')
        db.execute('DELETE FROM company WHERE id=?', (company,))
        db.execute('DELETE FROM company_mark WHERE company=?', (company,))


def save(db, new_items, now):
    """새로 들어온 글 수를 돌려준다. 이미 있는 글은 고치고, 표시는 건드리지 않는다."""
    added = 0
    with db:
        for item in new_items:
            row = {**asdict(item), 'key': title_key(item.title), 'last_seen': now}
            old = db.execute('SELECT * FROM item WHERE source=? AND url=?', (item.source, item.url)).fetchone()
            if not old:
                row['first_seen'] = now
                db.execute(f"INSERT INTO item ({','.join(row)}) VALUES ({','.join('?' * len(row))})", [*row.values()])
                added += 1
                continue
            if old['due_type'] == 'date' and item.due_type == 'unknown':
                for k in ('due_type', 'due', 'due_text', 'start'):
                    del row[k]
            elif old['due'] and item.due and old['due'] != item.due:
                row['prev_due'] = old['due']
            db.execute(f"UPDATE item SET {','.join(k + '=?' for k in row)} WHERE id=?", [*row.values(), old['id']])
    return added


def _groups(db, company):
    """같은 공고끼리 묶은 목록. 잘못 묶으면 한쪽이 숨으므로 조금이라도 다르면 따로 둔다."""
    groups = {}
    for r in db.execute('SELECT item.*, own.star, own.applied, own.hidden, own.memo, fact.my_due, fact.my_kind FROM item '
                        'LEFT JOIN company_mark own ON own.item_id = item.id AND own.company = ? '
                        'LEFT JOIN company_mark fact ON fact.item_id = item.id AND fact.company = 0 ORDER BY item.id', (company,)):
        r = dict(r)
        same = (r['key'], r['due'][:10]) if r['due_type'] == 'date' and r['key'] else r['id']
        near = groups.setdefault(same, [])
        group = next((g for g in near if all(_same(r, x) for x in g)), None)
        group.append(r) if group else near.append([r])
    out = [g for near in groups.values() for g in near]
    # 중소벤처기업부는 산하 기관의 공고를 마감일 없이 한 번 더 올린다. 제목이 같은 공고들의 마감일이 하나면 거기에 붙인다
    for alone in [g for g in out if g[0]['source'] == 'mss' and g[0]['due_type'] == 'unknown' and g[0]['key']]:
        same = [g for g in out if g[0]['key'] == alone[0]['key'] and all(_same(alone[0], x) for x in g)]
        if len({(g[0]['due'] or '')[:10] for g in same}) == 1:
            same[0].extend(alone)
            out.remove(alone)
    return sorted(out, key=lambda g: g[0]['id'])


def _same(a, b):
    """제목과 마감이 같은 두 글이 정말 같은 공고인지. 출처는 다르고 기관과 지역은 같아야 한다."""
    one, two = (re.sub(r'\s', '', x['org']) for x in (a, b))
    # K-Startup은 창업진흥원이 운영한다. 같은 공고인데 기관 이름만 장관, 원장, 영문으로 다르게 적는다
    home = {a['source'], b['source']} == {'kised', 'kstartup'} or 'mss' in (a['source'], b['source'])
    return (a['source'] != b['source'] and (home or one in two or two in one)
            and (not a['region'] or not b['region'] or a['region'] == b['region'])
            and (not a['memo'] or not b['memo'] or a['memo'] == b['memo']))


def items(db, now, company=1):
    """화면에 보여 줄 글. now는 한국 시간 'YYYY-MM-DDTHH:MM'."""
    long_ago = (datetime.fromisoformat(now) - timedelta(days=60)).strftime('%Y-%m-%dT%H:%M')
    out = []
    for group in _groups(db, company):
        r = group[0]
        for m in MARKS:
            r[m] = next((g[m] for g in group if g[m]), 0 if m in MARKS[:3] else '')
        for k in ('region', 'target', 'summary', 'start'):
            r[k] = next((g[k] for g in group if g[k]), r[k])
        if r['due_type'] == 'date':
            r['due'] = max((g['due'] or '' for g in group), key=len)
        if r['my_due']:
            r['due_type'], r['due'] = 'date', r['my_due']
        if r['my_kind']:
            r['kind'] = r['my_kind']
        r['also'] = [{'org': g['org'], 'url': g['url']} for g in group[1:]]
        kept = r['star'] or r['applied'] or r['memo'] or r['my_due']
        r['old'] = r['due_type'] == 'unknown' and bool(r['posted']) and r['posted'] < long_ago[:10]
        if r['due_type'] == 'date':
            r['ended'] = r['due'] < (now if 'T' in r['due'] else now[:10])
            if r['ended'] and not kept:
                continue
        else:
            r['ended'] = False
            if not kept and max(g['last_seen'] for g in group) < long_ago:
                continue
            if not kept and r['due_type'] == 'none' and r['posted'] and r['posted'] < long_ago[:10]:
                continue
        del r['key']
        out.append(r)
    return out


def mark(db, item_id, company=1, **fields):
    """묶인 공고 전체에 같은 표시를 남긴다."""
    if not fields or set(fields) - set(MARKS):
        raise ValueError('모르는 표시 항목')
    group = next((g for g in _groups(db, company) if any(r['id'] == item_id for r in g)), None)
    if not group:
        raise KeyError(item_id)
    with db:
        for r in group:
            for k, v in fields.items():
                who = 0 if k in FACTS else company
                db.execute('INSERT OR IGNORE INTO company_mark (company, item_id) VALUES (?,?)', (who, r['id']))
                db.execute(f'UPDATE company_mark SET {k}=? WHERE company=? AND item_id=?', (v, who, r['id']))


def log_run(db, source, at, ok, count, error):
    with db:
        db.execute('INSERT INTO run VALUES (?,?,?,?,?)', (source, at, int(ok), count, error))


def source_status(db):
    out = {}
    for r in db.execute('SELECT * FROM run ORDER BY at, rowid'):
        s = out.setdefault(r['source'], {'last_ok': None, 'last_count': 0})
        s.update(at=r['at'], ok=bool(r['ok']), error=r['error'])
        if r['ok']:
            s.update(last_ok=r['at'], last_count=r['count'])
    return out
