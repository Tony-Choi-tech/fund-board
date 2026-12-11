import base64
import http.client
import json
import re
import unittest
from unittest import mock

from app import server
from tests.test_server import Site


class Share(Site):
    def setUp(self):
        super().setUp()
        for name, value in (('office_address', lambda: '127.0.0.1'), ('OFFICE_PORT', 0)):  # 시험에서는 회사 회선에 열지 않는다
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.srv.open_office(False, 1))

    def post(self, path, body=None, **headers):
        code, answer, _ = self.ask('POST', path, body or {}, **headers)
        return code, json.loads(answer)

    def office(self):
        return json.loads(self.ask('GET', '/api/status')[1])['office']

    def open(self):
        code, answer = self.post('/api/office', {'on': True, 'company': 1})
        self.assertEqual(code, 200)
        return re.fullmatch(r'http://(127\.0\.0\.1:\d+)/', answer['office'])[1]

    def visit(self, place, method='GET', path='/', body=None, **headers):
        c = http.client.HTTPConnection(place, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, body, headers)
        r = c.getresponse()
        return r.status, r.read().decode(), r

    def test_closed_until_asked_and_closes_again(self):
        self.assertIsNone(self.office())
        place = self.open()
        self.assertEqual(self.office(), f'http://{place}/')
        self.assertEqual(self.open(), place)  # 두 번 켜도 하나만 연다
        self.assertEqual(self.visit(place)[0], 200)
        self.assertEqual(self.post('/api/office', {'on': False, 'company': 1}), (200, {'office': None}))
        self.assertIsNone(self.office())
        with self.assertRaises(OSError):
            self.visit(place)

    def test_visitors_see_notices_without_marks(self):
        self.post('/api/company', {'id': 1, 'name': '가회사', 'words': '새', 'avoid': '비밀낱말'})
        self.post('/api/mark', {'id': 1, 'star': 1, 'applied': 1, 'hidden': 1, 'memo': '비밀메모', 'my_kind': 'event', 'my_due': '2099-01-02'})
        _, page, r = self.visit(self.open())
        for secret in ('비밀메모', '비밀낱말', '<img src=x'):
            self.assertNotIn(secret, page)
        seen = json.loads(re.search(r'window\.SNAPSHOT = (.*)</script>', page)[1])
        one = next(i for i in seen['items'] if i['id'] == 1)
        self.assertEqual([one[k] for k in ('star', 'applied', 'hidden', 'memo', 'my_due', 'my_kind')], [0, 0, 0, '', '', ''])
        self.assertEqual((one['due'], one['kind']), ('2099-01-02', 'event'))  # 바로잡은 사실은 함께 쓴다
        self.assertNotRegex(page, r'(src|href)="app\.')
        for code in json.loads(re.search(r'<script type="importmap">(.*)</script>', page)[1])['imports'].values():
            self.assertNotRegex(base64.b64decode(code.split(',')[1]).decode(), r'''from ?['"]\./''')  # 옆 파일은 주지 않으므로 부르면 하이킹 화면이 안 뜬다
        self.assertIn("default-src 'none'", r.headers['Content-Security-Policy'])

    def test_visitors_change_nothing(self):
        place = self.open()
        for path in ('/api/items', '/api/status', '/app.js', '/../data/board.sqlite3'):
            self.assertEqual(self.visit(place, path=path)[0], 404, path)
        for path in ('/api/mark', '/api/company', '/api/company/delete', '/api/collect', '/api/office'):
            self.assertEqual(self.visit(place, 'POST', path, '{"id": 1, "star": 1}', **{'Content-Type': 'application/json'})[0], 501, path)
        self.assertEqual(self.visit(place, Host='evil.example')[0], 403)

    def test_closes_when_the_pc_moves_to_another_network(self):
        place = self.open()
        with mock.patch.object(server, 'office_address', return_value='10.0.0.7'):
            self.assertIsNone(self.office())
        with self.assertRaises(OSError):
            self.visit(place)

    def test_only_this_pc_opens_it(self):
        name = 'pc.example.ts.net'
        (self.db.parent / 'phone-host.txt').write_text(name, 'utf-8')
        self.assertEqual(self.post('/api/office', {'on': True, 'company': 1}, Host=name)[0], 400)
        for bad in ({}, {'on': 1, 'company': 1}, {'on': True}, []):
            self.assertEqual(self.post('/api/office', bad or {'x': 1})[0], 400)
        self.assertIsNone(self.office())


if __name__ == '__main__':
    unittest.main()
