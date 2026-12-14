import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from app import server
from app.collect import now
from app.fetch import read_text
from app.store import Item, log_run, open_db, save


class Site(unittest.TestCase):
    """임시 DB로 켠 서버."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'board.sqlite3'
        with closing(open_db(self.db)) as db:
            save(db, [Item('kised', '가기관', '<img src=x onerror=alert(1)>', 'https://a.kr/1', 'gov', 'always')], '2026-12-01T09:00')
            save(db, [Item('kised', '가기관', '[부산] 새 공고', 'https://a.kr/2', 'gov', 'always')], now())
        self.srv = server.make_server(self.db, 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        self.addCleanup(c.close)
        head = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json', **{k.replace('_', '-'): v for k, v in headers.items()}}
        c.request(method, path, body if body is None or isinstance(body, str) else json.dumps(body), head)
        r = c.getresponse()
        return r.status, r.read(), r


class Server(Site):
    def test_items(self):
        status, body, r = self.ask('GET', '/api/items')
        a, b = json.loads(body)['items']
        self.assertEqual((status, a['new'], b['new'], b['fold']), (200, False, True, ''))
        self.assertIn("default-src 'self'", r.headers['Content-Security-Policy'])

    def test_status_lists_every_source(self):
        s = json.loads(self.ask('GET', '/api/status')[1])
        self.assertIn('K-Startup', [x['name'] for x in s['sources']])
        self.assertTrue(s['links'])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.ask('GET', '/api/items', Host='evil.example')[0], 403)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'star': 1}, Origin='https://evil.example')[0], 403)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'star': 1}, Content_Type='text/plain')[0], 403)

    def test_phone_address_works_only_when_written_down(self):
        name = 'pc.example.ts.net'
        self.assertEqual(self.ask('GET', '/api/items', Host=name)[0], 403)
        (self.db.parent / 'phone-host.txt').write_text(name + '\n', 'utf-8')
        self.assertEqual(self.ask('GET', '/api/items', Host=name)[0], 200)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'star': 1}, Host=name, Origin=f'https://{name}')[0], 200)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'star': 1}, Host=name, Origin='https://evil.example')[0], 403)

    def test_settings_saved_by_notepad_still_work(self):
        name = 'pc.example.ts.net'
        for charset in ('utf-8-sig', 'utf-16'):
            (self.db.parent / 'phone-host.txt').write_text(name, charset)
            self.assertEqual(self.ask('GET', '/api/items', Host=name)[0], 200, charset)
        memo = self.db.parent / 'env'
        memo.write_bytes('# 인증키\nA=1'.encode('cp949'))
        self.assertEqual(read_text(memo), '# 인증키\nA=1')

    def test_last_means_last_success(self):
        with closing(open_db(self.db)) as db:
            log_run(db, 'nipa', '2026-12-11T09:00', True, 3, '')
            log_run(db, 'nipa', '2026-12-11T12:00', False, 0, '접속되지 않음')
        s = json.loads(self.ask('GET', '/api/status')[1])
        self.assertEqual(s['last'], '2026-12-11T09:00')
        self.assertTrue(s['version'])

    def test_companies(self):
        post = lambda path, body: (lambda r: (r[0], json.loads(r[1])))(self.ask('POST', path, body))
        code, made = post('/api/company', {'name': '서울 회사', 'region': '서울', 'words': '새'})
        self.assertEqual(code, 200)
        see = lambda c: {i['title']: (i['fold'], i['words'], i['star']) for i in json.loads(self.ask('GET', f'/api/items?company={c}')[1])['items']}
        self.assertEqual(see(made['id'])['[부산] 새 공고'], ('부산 지역 공고', ['새'], 0))
        self.assertEqual(see(1)['[부산] 새 공고'], ('', [], 0))
        self.assertEqual(post('/api/mark', {'id': 2, 'company': made['id'], 'star': 1})[0], 200)
        self.assertEqual((see(made['id'])['[부산] 새 공고'][2], see(1)['[부산] 새 공고'][2]), (1, 0))
        self.assertEqual(post('/api/mark', {'id': 2, 'company': 99, 'star': 1})[0], 404)
        self.assertEqual(post('/api/company', {'id': made['id'], 'name': '고친 이름'})[0], 200)
        self.assertEqual([c['name'] for c in json.loads(self.ask('GET', '/api/status')[1])['companies']], ['우리 회사', '고친 이름'])
        self.assertEqual(post('/api/company', {'id': 99, 'name': '없는 회사'})[0], 404)
        self.assertEqual(post('/api/company', {'name': ''})[0], 400)
        self.assertEqual(post('/api/company/delete', {'id': made['id']})[0], 200)
        self.assertEqual(post('/api/company/delete', {'id': 1})[0], 400)
        for odd in ('99', 'x', ''):  # 지워진 회사를 보던 화면은 첫 회사로 돌아온다
            self.assertEqual(json.loads(self.ask('GET', f'/api/items?company={odd}')[1])['company'], 1)

    def test_mark(self):
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'star': 1, 'memo': '메모'}, Origin=f'http://127.0.0.1:{self.port}')[0], 200)
        self.assertEqual(json.loads(self.ask('GET', '/api/items')[1])['items'][0]['memo'], '메모')
        for bad in ({'id': 1, 'title': 'x'}, {'id': 1, 'my_due': '내일'}, {'id': 1, 'my_due': '2026-13-01'}, {'id': 1, 'my_kind': 'x'},
                    {'id': 1, 'star': 'yes'}, {'id': 1, 'memo': 'x' * 3000}, {'star': 1}, [], 'not json'):
            self.assertEqual(self.ask('POST', '/api/mark', bad)[0], 400, bad)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 99, 'star': 1})[0], 404)
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'hidden': 1797000000000})[0], 200)  # 제외한 때를 담는다
        self.assertEqual(self.ask('POST', '/api/mark', {'id': 1, 'hidden': -1})[0], 400)

    def test_files_outside_web_are_hidden(self):
        for path in ('/../app/server.py', '/%2e%2e/app/server.py', '/..%5Capp%5Cserver.py', '/C:/Windows/win.ini', '/vendor', '/none.js'):
            self.assertEqual(self.ask('GET', path)[0], 404, path)

    def test_collect_runs_once(self):
        with mock.patch.object(server, 'collect') as run:
            self.assertEqual(self.ask('POST', '/api/collect', {})[0], 202)
        run.assert_called_once()

    def test_knows_itself(self):
        self.assertTrue(server.already_running(self.port))
        self.assertFalse(server.already_running(1))


class Times(unittest.TestCase):
    def test_next_time(self):
        for at, want in (('2026-12-14T08:59', '2026-12-14T09:00'), ('2026-12-14T09:00', '2026-12-14T10:30'),
                         ('2026-12-14T10:30', '2026-12-14T12:00'), ('2026-12-14T20:59', '2026-12-14T21:00'),
                         ('2026-12-14T21:00', '2026-12-15T09:00'), ('2026-12-31T23:10', '2027-01-01T09:00'),
                         ('2026-12-14T03:00', '2026-12-14T09:00')):
            self.assertEqual(server.next_time(at), want)


if __name__ == '__main__':
    unittest.main()
