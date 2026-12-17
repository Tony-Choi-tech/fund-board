import base64
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as Made
from unittest import mock

import anthropic

from app import auto
from app.store import Item, open_db, save
from tests.test_summary import AT, PAGE, client


class GitHub(BaseHTTPRequestHandler):
    """비공개 저장소의 파일 읽기와 쓰기만 흉내 낸다."""
    def log_message(self, *_):
        pass

    def reply(self, code, body=b'{}'):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        body = self.server.files.get(self.path.rsplit('/', 1)[1])
        if body is None:
            return self.reply(404)
        self.reply(200, body if 'raw' in self.headers['Accept'] else json.dumps({'sha': str(hash(body)), 'content': ''}).encode())

    def do_PUT(self):
        name, sent = self.path.rsplit('/', 1)[1], json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        old = self.server.files.get(name)
        if self.server.busy or sent.get('sha') != (old and str(hash(old))):
            self.server.busy = False
            return self.reply(409)
        self.server.files[name] = base64.b64decode(sent['content'])
        self.reply(200)


class Auto(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.db = Path(box.name) / 'web.sqlite3'
        self.hub = ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        self.hub.files, self.hub.busy = {}, False
        threading.Thread(target=self.hub.serve_forever, daemon=True).start()
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        here = mock.patch.object(auto, 'API', f'http://127.0.0.1:{self.hub.server_port}')
        here.start()
        self.addCleanup(here.stop)
        self.put('marks.json', {'companies': [{'id': 3, 'name': '가', 'region': '서울'}], 'marks': {}, 'kept': {}})

    def put(self, name, doc):
        self.hub.files[name] = json.dumps(doc).encode()

    def get(self, name):
        return json.loads(self.hub.files[name])

    def notices(self, *found, due='2026-12-19'):
        with closing(open_db(self.db)) as db:
            save(db, [Item('kstartup', '기관', title, f'https://k/{n}', 'gov', 'date', due=due) for n, title in found], AT)

    def work(self, ai=None, read=lambda url: PAGE):
        return auto.work(self.db, auto.Store('a/b-marks', 't'), ai or client(), AT, read)

    def test_summarizes_wanted_notices_once(self):
        self.notices((1, '모집'), (2, '[부산] 모집'), (3, '제외한 모집'))
        marks = self.get('marks.json')
        self.put('marks.json', {**marks, 'marks': {'0 https://k/3': {'hidden': 1}}})
        self.hub.busy = True  # 같은 순간에 동료가 표시를 저장했다
        said = self.work()
        self.assertEqual(list(self.get('summaries.json')['items']), ['https://k/1'])
        self.assertIn('기업당 최대', self.get('bodies.json')['https://k/1'])
        self.assertTrue('1건 요약' in said and '모집' not in said and 'k/1' not in said, said)
        again = client()
        self.work(again)
        again.messages.create.assert_not_called()

    def test_without_company_conditions_spends_nothing(self):
        self.notices((1, '모집'))
        ai = client()
        for doc in ({'marks': {}, 'kept': {}}, None):
            self.put('marks.json', doc)
            self.work(ai)
        self.hub.files.clear()
        self.work(ai)
        ai.messages.create.assert_not_called()

    def test_forty_at_a_time_then_the_rest(self):
        self.notices(*((n, f'모집 {n}번째 공고') for n in range(45)))
        self.work()
        self.assertEqual(len(self.get('summaries.json')['items']), 40)
        self.work()
        self.assertEqual(len(self.get('bodies.json')), 45)

    def test_month_limit_is_kept_in_the_store(self):
        self.notices((1, '모집'))
        self.put('summaries.json', {'spent': {'2026-12': 29.95}, 'items': {}})
        ai = client()
        self.assertIn('30달러', self.work(ai))
        ai.messages.create.assert_not_called()

    def test_a_site_that_stays_shut_is_not_the_notices_fault(self):
        self.notices(*((n, f'모집 {n}번째 공고') for n in range(5)))
        read = mock.Mock(side_effect=TimeoutError('늦음'))
        self.assertIn('세 번 끊김', self.work(read=read))
        self.assertEqual(read.call_count, 3)
        self.assertEqual({e['fails'] for e in self.get('summaries.json')['items'].values()}, {0})

    def test_notices_with_time_left_go_by_batch_at_half_price(self):
        self.notices((1, '모집'), (2, '둘째 모집'), due='2026-12-20')
        self.notices((3, '급한 모집'))
        ai = client()
        reply, jobs = ai.messages.create.return_value, mock.Mock()
        jobs.create.return_value = Made(id='b1')
        jobs.retrieve.return_value = Made(processing_status='in_progress')
        jobs.results.return_value = [Made(custom_id='1', result=Made(type='expired')), Made(custom_id='0', result=Made(type='succeeded', message=reply))]
        ai.messages.batches = jobs
        self.assertIn('배치로 2건 맡김', self.work(ai))
        self.assertEqual(list(self.get('summaries.json')['items']), ['https://k/3'])  # 급한 것만 바로
        one = self.get('summaries.json')['spent']['2026-12']
        self.assertIn('기다리는 것 2건', self.work(ai))
        self.assertEqual((jobs.create.call_count, ai.messages.create.call_count), (1, 1))  # 기다리는 동안 다시 맡기지 않는다
        self.assertGreater(self.get('summaries.json')['batch']['held'], 0)
        jobs.retrieve.side_effect = anthropic.APIConnectionError(request=None)
        self.assertIn('기다리는 것 2건', self.work(ai))
        jobs.retrieve.side_effect, jobs.retrieve.return_value = None, Made(processing_status='ended')
        jobs.create.return_value = Made(id='b2')
        self.assertIn('맡긴 것 1건 찾아옴', self.work(ai))
        doc = self.get('summaries.json')
        self.assertIn('line', doc['items']['https://k/1'])
        self.assertIn('기업당 최대', self.get('bodies.json')['https://k/1'])
        self.assertAlmostEqual(doc['spent']['2026-12'], one * 1.5)
        self.assertEqual(doc['batch']['id'], 'b2')  # 시간이 지난 것은 다시 맡긴다
        self.assertEqual([w['url'] for w in self.get('batch.json').values()], ['https://k/2'])

    def test_a_lost_batch_does_not_block_the_next_one(self):
        self.notices((1, '모집'), due='2026-12-30')
        self.put('summaries.json', {'spent': {}, 'items': {}, 'batch': {'id': 'old', 'held': 1}})
        ai = client()
        ai.messages.batches = jobs = mock.Mock()
        jobs.retrieve.return_value = Made(processing_status='ended')
        jobs.results.return_value = [Made(custom_id='0', result=Made(type='expired'))]
        jobs.create.return_value = Made(id='new')
        self.work(ai)
        self.assertEqual(self.get('summaries.json')['batch']['id'], 'new')

    def test_batch_stays_under_the_month_limit(self):
        self.notices((1, '모집'), due='2026-12-30')
        self.put('summaries.json', {'spent': {'2026-12': 29.95}, 'items': {}})
        ai = client()
        ai.messages.batches = mock.Mock()
        self.assertIn('30달러', self.work(ai))
        ai.messages.batches.create.assert_not_called()

    def test_ended_notices_go_unless_marked(self):
        old = lambda n: (f'https://k/{n}', {'title': '가', 'due': '2026-12-01', 'line': '함'})
        doc, bodies = {'spent': {}, 'items': dict([old(1), old(2)])}, {'https://k/1': '글', 'https://k/2': '글'}
        auto.tidy(doc, bodies, {'0 https://k/2': {'star': 1}}, AT)
        self.assertEqual((list(doc['items']), list(bodies)), (['https://k/2'], ['https://k/2']))

    def test_public_log_never_shows_what_went_wrong(self):
        env = {'GITHUB_REPOSITORY': 'a/b', 'MARK_TOKEN': 'github_pat_' + 'x' * 30, 'ANTHROPIC_API_KEY': 'k'}
        with mock.patch.dict(os.environ, env), mock.patch.object(auto, 'work', side_effect=KeyError('https://k/1 비밀')), self.assertRaises(SystemExit) as e:
            auto.main()
        self.assertNotIn('비밀', str(e.exception))

    def test_without_keys_it_steps_aside(self):
        with mock.patch.object(auto, 'api_key', return_value=''), contextlib.redirect_stdout(io.StringIO()) as out:
            auto.main()
        self.assertIn('건너뜀', out.getvalue())


if __name__ == '__main__':
    unittest.main()
