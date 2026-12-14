"""이 PC에서만 열리는 작은 웹 서버."""
import ipaddress
import json
import socket
import threading
import time
import urllib.request
from contextlib import closing
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import share
from .collect import collect, collecting, now, stale
from .fetch import read_text
from .match import ALSO, REGIONS, TRADES, fold_reason, found_words
from .sources import LINKS, SOURCES
from .store import MARKS, companies, drop_company, items, mark, open_db, save_company, source_status

PORT = 8765
OFFICE_PORT = 8766  # 동료가 보는 주소. Tony가 켰을 때만 연다
WEB = Path(__file__).parent.parent / 'web'
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
         '.woff2': 'font/woff2', '.png': 'image/png', '.svg': 'image/svg+xml'}


def board(path, wanted=None, marks=True):
    """고른 회사에 맞춰 정리한 공고. 없는 회사를 물으면 첫 회사로 보여 준다. marks가 아니면 관심, 지원함, 제외, 메모를 뺀다."""
    with closing(open_db(path)) as db:
        known = companies(db)
        company = next((c for c in known if str(c['id']) == str(wanted)), known[0])
        found = items(db, now(), company['id'] if marks else 0)
        # 출처를 처음 붙인 날 들어온 글은 모두 새 글이므로 '새로 옴'으로 세지 않는다.
        first = dict(db.execute('SELECT source, MIN(first_seen) FROM item GROUP BY source').fetchall())
    today = date.fromisoformat(now()[:10])
    for i in found:
        i['words'] = found_words(i, company)
        i['fold'] = fold_reason(i, company, today) or ('올린 지 60일 지남' if i['old'] else '')
        i['new'] = i['first_seen'][:10] == now()[:10] and i['first_seen'] != first[i['source']]
    return {'now': now(), 'company': company['id'], 'items': found}


def status(path):
    with closing(open_db(path)) as db:
        runs, known = source_status(db), companies(db)
    return {'app': 'fund-board', 'collecting': collecting(), 'last': max((r['last_ok'] for r in runs.values() if r['last_ok']), default=None),
            'version': str(max(f.stat().st_mtime_ns for f in WEB.iterdir())),
            'sources': [{'id': s.id, 'name': s.name, 'home': s.home, **runs.get(s.id, {'ok': None, 'error': ''})} for s in SOURCES],
            'companies': known, 'choices': {'region': list(REGIONS), 'trades': list(TRADES), 'also': ALSO},
            'links': [dict(zip(('name', 'url', 'why'), x)) for x in LINKS]}


def snapshot(path, company):
    """동료에게 보여 줄 공고. 표시와 회사 조건은 넣지 않는다."""
    seen, all_ = board(path, company, marks=False), status(path)
    for i in seen['items']:
        i.update(my_due='', my_kind='')
    mine = next(c for c in all_['companies'] if c['id'] == seen['company'])
    return {**seen, 'status': {**{k: all_[k] for k in ('last', 'sources', 'links')}, 'collecting': False,
                               'companies': [{'id': mine['id'], 'name': mine['name'], 'words': bool(mine['words'])}]}}


def check_mark(data):
    """보낸 표시가 올바르면 (공고 번호, 회사 번호, 표시), 아니면 ValueError."""
    if not isinstance(data, dict) or type(data.get('id')) is not int or type(data.get('company', 1)) is not int:
        raise ValueError('번호가 없음')
    fields = {k: v for k, v in data.items() if k not in ('id', 'company')}
    for k, v in fields.items():
        if k == 'hidden':  # 제외한 때(1970년부터 센 밀리초)를 담는다. 0은 되돌림
            ok = type(v) is int and 0 <= v < 10 ** 14
        elif k in ('star', 'applied'):
            ok = v in (0, 1) and not isinstance(v, str)
        elif k == 'memo':
            ok = isinstance(v, str) and len(v) <= 2000
        elif k == 'my_due':
            ok = v == '' or isinstance(v, str) and len(v) in (10, 16) and bool(datetime.fromisoformat(v))
        elif k == 'my_kind':
            ok = v in ('', 'invest', 'gov', 'event', 'news')
        else:
            ok = False
        if not ok:
            raise ValueError(f'{k} 값이 올바르지 않음')
    if not fields or set(fields) - set(MARKS):
        raise ValueError('표시할 내용이 없음')
    return data['id'], data.get('company', 1), fields


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=b'', kind='application/json; charset=utf-8', policy=(
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in {'Content-Type': kind, 'Content-Length': len(body), 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff',
                     'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': policy}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)


class Guest(Page):
    """동료가 여는 주소. 보기 전용 화면 한 쪽만 주고 아무것도 받지 않는다."""
    timeout = 20

    def do_GET(self):
        if f"http://{self.headers.get('Host')}/" != self.server.address:
            return self.reply(403, {'error': '주소가 다름'})
        if urlsplit(self.path).path != '/':
            return self.reply(404, {'error': '없는 주소'})
        html = share.page(snapshot(self.server.db, self.server.company))
        self.reply(200, html.encode(), 'text/html; charset=utf-8', share.POLICY)


class Handler(Page):
    def mine(self):
        """다른 사이트가 이 서버로 몰래 보낸 요청이면 거절한다."""
        port = self.server.server_address[1]
        hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        origins = {f'http://{h}' for h in hosts}
        phone = self.server.db.parent / 'phone-host.txt'  # 핸드폰에서 쓰는 개인 연결 주소. 이 파일이 없으면 PC에서만 열린다
        if phone.exists() and (name := read_text(phone).strip()):
            hosts.add(name)
            origins.add(f'https://{name}')
        origin = self.headers.get('Origin')
        ok = self.headers.get('Host') in hosts and (not origin or origin in origins)
        if self.command == 'POST':
            ok = ok and self.headers.get('Content-Type', '').split(';')[0] == 'application/json'
        if not ok:
            self.reply(403, {'error': '이 PC의 화면에서만 쓸 수 있음'})
        return ok

    def do_GET(self):
        if not self.mine():
            return
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == '/api/items':
            return self.reply(200, board(self.server.db, *parse_qs(url.query).get('company', [])[:1]))
        if path == '/api/status':
            return self.reply(200, {**status(self.server.db), 'office': self.server.office_now()})
        file = (WEB / (path.lstrip('/') or 'index.html')).resolve()
        if not file.is_relative_to(WEB.resolve()) or file.suffix not in TYPES or not file.is_file():
            return self.reply(404, {'error': '없는 주소'})
        self.reply(200, file.read_bytes(), TYPES[file.suffix])

    def do_POST(self):
        if not self.mine():
            return
        if self.path == '/api/collect':
            # 모으는 글은 회사와 상관없이 같다. 회사를 바꿔 누를 때마다 같은 사이트를 다시 열지 않는다
            with closing(open_db(self.server.db)) as db:
                need = stale(db, now(), 10, 0)
            if need:
                threading.Thread(target=collect, args=(self.server.db, need), daemon=True).start()
            return self.reply(202, {'started': bool(need)})
        if self.path not in ('/api/mark', '/api/company', '/api/company/delete', '/api/office'):
            return self.reply(404, {'error': '없는 주소'})
        try:
            size = int(self.headers.get('Content-Length', 0))
            if size > 20_000:
                raise ValueError('너무 김')
            data, answer = json.loads(self.rfile.read(size)), {'ok': True}
            if self.path == '/api/office':
                if self.headers['Host'].split(':')[0] not in ('127.0.0.1', 'localhost'):
                    raise ValueError('이 PC에서만 켜고 끌 수 있음')
                if not isinstance(data, dict) or type(data.get('on')) is not bool or type(data.get('company')) is not int:
                    raise ValueError('값이 올바르지 않음')
                return self.reply(200, {'office': self.server.open_office(data['on'], data['company'])})
            with closing(open_db(self.server.db)) as db:
                if self.path == '/api/mark':
                    item_id, company, fields = check_mark(data)
                    if company not in [c['id'] for c in companies(db)]:
                        raise KeyError(company)
                    mark(db, item_id, company, **fields)
                else:
                    company = data.pop('id', None) if isinstance(data, dict) else None
                    if company is not None and type(company) is not int:
                        raise ValueError('번호가 올바르지 않음')
                    if self.path == '/api/company':
                        answer = {'id': save_company(db, data, company)}
                    else:
                        drop_company(db, company)
        except ValueError as e:
            return self.reply(400, {'error': str(e)})
        except KeyError:
            return self.reply(404, {'error': '없는 공고나 회사'})
        self.reply(200, answer)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # 윈도우에서는 켜 두면 같은 포트에 두 번 열린다
    daemon_threads = True


class Site(Server):
    """Tony가 쓰는 사이트. 동료가 보는 주소를 켜고 끈다."""

    def __init__(self, db, port):
        super().__init__(('127.0.0.1', port), Handler)
        self.db, self.office, self.lock = db, None, threading.Lock()

    def office_now(self):
        """동료가 보는 주소. 꺼져 있으면 None. PC가 다른 회선으로 옮겨 갔으면 닫는다."""
        with self.lock:
            if self.office and self.office.server_address[0] != office_address():
                self._close()
            return self.office and self.office.address

    def open_office(self, on, company):
        with self.lock:
            if self.office and not on:
                self._close()
            elif on and not self.office:
                if not (place := office_address()):
                    raise ValueError('회사 회선에 연결되어 있지 않음')
                try:
                    self.office = Server((place, OFFICE_PORT), Guest)
                except OSError as e:
                    raise ValueError(f'{OFFICE_PORT}번 자리를 열지 못함') from e
                self.office.address = 'http://{}:{}/'.format(*self.office.server_address)
                self.office.db = self.db
                threading.Thread(target=self.office.serve_forever, daemon=True).start()
            if self.office:
                self.office.company = company
            return self.office and self.office.address

    def _close(self):
        self.office.shutdown()
        self.office.server_close()
        self.office = None


def office_address():
    """이 PC가 지금 회선에서 쓰는 주소. 인터넷에 바로 드러나는 주소면 쓰지 않는다."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('192.0.2.1', 9))  # 실제로 보내지는 않고, 어느 주소로 나가는지만 본다
        except OSError:
            return None
        place = s.getsockname()[0]
    return place if ipaddress.ip_address(place).is_private and not place.startswith(('127.', '169.254.')) else None


def make_server(db, port=PORT):
    return Site(db, port)


def already_running(port=PORT):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/status', timeout=3) as r:
            return json.load(r).get('app') == 'fund-board'
    except (OSError, ValueError):
        return False


TIMES = ('09:00', '10:30', '12:00', '15:00', '18:00', '21:00')  # 자동으로 모으는 시각. 밤에는 쉰다


def next_time(at):
    """at('YYYY-MM-DDTHH:MM') 뒤에 처음 오는 수집 시각."""
    later = [t for t in TIMES if t > at[11:]]
    day = at[:10] if later else (date.fromisoformat(at[:10]) + timedelta(days=1)).isoformat()
    return f'{day}T{(later or TIMES)[0]}'


def keep_fresh(db):
    """켤 때 한 번, 그 뒤에는 TIMES의 시각마다 모은다. 방금(1시간 안에) 모은 출처는 건너뛴다."""
    due = now()
    while True:
        if now() >= due:  # 시계를 보고 정하므로 PC가 잠들었다 깨어나도 지나간 시각을 바로 챙긴다
            try:
                with closing(open_db(db)) as found:
                    need = stale(found, now(), 60, 0)
                if need:
                    collect(db, need)
            except Exception as e:  # 여기서 멈추면 껐다 켤 때까지 새 공고가 들어오지 않는다
                print(f'자동 수집을 하지 못함. 다음 시각에 다시 함: {type(e).__name__}')
            due = next_time(now())
        time.sleep(30)
