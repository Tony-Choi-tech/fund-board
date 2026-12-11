import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from app import collect as c
from app.sources import Source
from app.store import Item, items, log_run, open_db, source_status


def src(sid, parse, **kw):
    return Source(sid, sid, f'https://{sid}.kr/', 'gov', [f'https://{sid}.kr/'], parse, **kw)


def good(s, page, url, today):
    return [Item(s.id, s.name, '모집 공고', s.home + '1', 'gov', 'unknown'),
            Item(s.id, s.name, '나쁜 주소', 'javascript:alert(1)', 'gov', 'unknown')]


def broken(s, page, url, today):
    raise RuntimeError('모양이 바뀜')


class Collect(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'board.sqlite3'

    def run_with(self, sources, fetch=lambda u: 'x', key=''):
        with mock.patch.object(c, 'SOURCES', sources), mock.patch.object(c, 'BY_HAND', []), mock.patch.object(c, 'fetch', fetch), mock.patch.object(c, 'api_key', lambda name: key):
            return c.collect(self.path)

    def state(self):
        with closing(open_db(self.path)) as db:
            return items(db, c.now()), source_status(db)

    def test_one_failure_does_not_stop_the_rest(self):
        r = self.run_with([src('bad', broken), src('ok', good)])
        got, status = self.state()
        self.assertEqual([i['source'] for i in got], ['ok'])
        self.assertEqual((status['bad']['ok'], status['ok']['ok'], r['new']), (False, True, 1))

    def test_zero_items_after_some_is_a_failure(self):
        self.run_with([src('ok', good)])
        self.run_with([src('ok', lambda *a: [])])
        got, status = self.state()
        self.assertEqual((len(got), status['ok']['ok']), (1, False))

    def test_network_error_keeps_old_items_and_hides_key(self):
        self.run_with([src('ok', good)])

        def down(url):
            raise OSError('cannot open ' + url)
        s = src('ok', good, needs_key=True)
        s.urls = ['https://ok.kr/?serviceKey={key}']
        self.run_with([s], down, key='SECRET')
        got, status = self.state()
        self.assertEqual(len(got), 1)
        self.assertNotIn('SECRET', status['ok']['error'])

    def test_board_of_news_with_zero_items_is_a_failure(self):
        board, rss = src('board', good), src('rss', good, may_be_empty=True)
        board.kind = rss.kind = 'news'
        self.run_with([board, rss])
        board.parse = rss.parse = lambda *a: []
        self.run_with([board, rss])
        status = self.state()[1]
        self.assertEqual((status['board']['ok'], status['rss']['ok']), (False, True))

    def test_pages_before_a_failure_are_kept(self):
        s = src('ok', good)
        s.urls = ['https://ok.kr/1', 'https://ok.kr/2']

        def second_down(url):
            if url.endswith('2'):
                raise TimeoutError()
            return 'x'
        self.run_with([s], second_down)
        got, status = self.state()
        self.assertEqual((len(got), status['ok']['ok']), (1, False))
        self.assertIn('일부만', status['ok']['error'])

    def test_deadline_in_the_notice_text_is_read_once(self):
        def board(s, page, url, today):
            i = Item(s.id, s.name, '사업 공고', s.home + '1', 'gov', 'unknown', due_text='사업 공고', posted='2026-12-11')
            i.docs = ['https://ok.kr/doc.md']
            return [i]
        opened, down = [], []

        def fetch(url):
            if url.endswith('.md'):
                opened.append(url)
                if down:
                    raise TimeoutError()
                return '접수기간 : 2026.12.11. ~ 2099.1.4. 14시까지'
            return 'x'
        down.append(1)
        self.run_with([src('ok', board)], fetch)
        got, status = self.state()
        self.assertEqual((got[0]['due_type'], status['ok']['ok'], len(opened)), ('unknown', True, 1))
        down.clear()
        for _ in range(3):  # 실패한 글은 다시 열고, 읽은 글은 다시 열지 않는다
            self.run_with([src('ok', board)], fetch)
            self.assertEqual(self.state()[0][0]['due'], '2099-01-04T14:00')
        self.assertEqual(len(opened), 2)

    def test_notice_page_gives_the_labelled_period_only(self):
        page = """<html><ul><li><strong>접수기간</strong><span> 2026-12-17 ~ 2099-01-06</span></li>
            <li><strong>사업담당자 연락처</strong><span>아무개(0400000000)</span></li></ul><p>사전검토 신청기간 : 2026-12-11 ~ 2026-12-12</p></html>"""

        def board(s, _, url, today):
            i = Item(s.id, s.name, '신규과제 공고', s.home + '1', 'gov', 'unknown', posted='2026-12-11')
            i.docs = ['https://ok.kr/view']
            return [i]
        self.run_with([src('ok', board)], lambda url: page if url.endswith('view') else 'x')
        got = self.state()[0][0]
        self.assertEqual((got['start'], got['due']), ('2026-12-17', '2099-01-06'))
        self.assertNotIn('아무개', got['due_text'])

    def test_empty_board_page_does_not_hide_the_next(self):
        def second_only(s, page, url, today):
            return good(s, page, url, today) if url.endswith('2') else []
        for key, count in (('', 1), ('KEY', 0)):  # API는 빈 쪽 뒤에 더 없으므로 호출을 아낀다
            s = src(f'ok{count}', second_only, needs_key=key)
            s.urls = ['https://ok.kr/1', 'https://ok.kr/2']
            self.run_with([s], key=key)
            self.assertEqual(self.state()[1][s.id]['last_count'], count)

    def test_what_to_collect_again(self):
        db = open_db(self.path)
        self.addCleanup(db.close)
        a, b, key = src('a', good), src('b', good), src('key', good, needs_key=True)
        t = lambda m: f'2026-12-11T{9 + m // 60:02}:{m % 60:02}'
        log_run(db, 'a', t(0), True, 1, '')
        log_run(db, 'b', t(0), False, 0, '접속되지 않음')
        log_run(db, 'key', t(0), False, 0, '인증키 필요')
        with mock.patch.object(c, 'SOURCES', [a, b, key]):
            with mock.patch.object(c, 'api_key', lambda name: ''):
                self.assertEqual(c.stale(db, t(10), 60, 30), set())
                self.assertEqual(c.stale(db, t(40), 60, 30), {'b'})
                self.assertEqual(c.stale(db, t(70), 60, 30), {'a', 'b'})
                self.assertEqual(c.stale(db, t(10), 60, 0), {'b'})
            with mock.patch.object(c, 'api_key', lambda name: 'K'):
                self.assertEqual(c.stale(db, t(10), 60, 30), {'key'})

    def test_missing_key_is_reported(self):
        self.run_with([src('api', good, needs_key=True)])
        self.assertIn('인증키', self.state()[1]['api']['error'])

    def test_each_source_uses_its_own_key_and_days(self):
        one, two = src('one', good, needs_key='A_KEY'), src('two', good, needs_key='B_KEY')
        one.urls, two.urls = ['https://one.kr/?k={key}&f={from}&t={to}&y={year}&n={next}'], ['https://two.kr/?k={key}']
        opened = []
        with mock.patch.object(c, 'SOURCES', [one, two]), mock.patch.object(c, 'BY_HAND', []), \
                mock.patch.object(c, 'fetch', lambda u: opened.append(u) or 'x'), mock.patch.object(c, 'api_key', {'A_KEY': 'a', 'B_KEY': ''}.get):
            c.collect(self.path)
        today = c.now()[:10]
        self.assertEqual(len(opened), 1)
        self.assertRegex(opened[0], rf'k=a&f=20\d\d-\d\d-\d\d&t={today}&y={today[:4]}&n={int(today[:4]) + 1}$')
        self.assertIn('인증키', self.state()[1]['two']['error'])

    def test_api_not_applied_for(self):
        self.assertIn('활용신청', c._why(HTTPError('https://apis.data.go.kr/x', 403, '', {}, None), 'k'))
        self.assertIn('403', c._why(HTTPError('https://a.kr/', 403, '', {}, None), 'k'))


if __name__ == '__main__':
    unittest.main()
