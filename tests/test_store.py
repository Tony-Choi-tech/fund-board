import sqlite3
import unittest

from app.store import Item, companies, drop_company, items, log_run, mark, open_db, prepare, save, save_company, source_status

NOW = '2026-12-11T09:00'


def it(**kw):
    d = dict(source='a', org='가기관', title='2027년 시험 지원사업 모집 공고', url='https://a.kr/1',
             kind='gov', due_type='date', due='2026-12-30')
    return Item(**{**d, **kw})


class Store(unittest.TestCase):
    def setUp(self):
        self.db = open_db(':memory:')
        self.addCleanup(self.db.close)

    def all(self, now=NOW):
        return items(self.db, now)

    def test_same_url_is_one(self):
        self.assertEqual(save(self.db, [it()], NOW), 1)
        self.assertEqual(save(self.db, [it()], NOW), 0)
        self.assertEqual(len(self.all()), 1)

    def test_extended_due_keeps_marks(self):
        save(self.db, [it()], NOW)
        i = self.all()[0]['id']
        mark(self.db, i, star=1, memo='서류 준비')
        save(self.db, [it(due='2027-01-10')], NOW)
        r = self.all()[0]
        self.assertEqual((r['due'], r['prev_due'], r['star'], r['memo']), ('2027-01-10', '2026-12-30', 1, '서류 준비'))

    def test_ministry_copy_without_deadline_joins_the_agency_notice(self):
        own = it(source='mss', org='중소벤처기업부', url='https://mss.kr/1', due_type='unknown', due=None)
        save(self.db, [own, it(source='b', org='창업진흥원')], NOW)
        r, = self.all()
        self.assertEqual((r['due'], [a['url'] for a in r['also']]), ('2026-12-30', ['https://mss.kr/1']))
        save(self.db, [it(source='c', org='다른 기관', url='https://c.kr/1')], NOW)
        self.assertEqual(len(self.all()), 2)
        save(self.db, [it(source='k', org='또 다른 기관', url='https://k.kr/1', due='2027-02-01')], NOW)
        self.assertEqual(len(self.all()), 4)  # 마감이 다른 글이 둘이면 어느 쪽인지 몰라 따로 둔다

    def test_excluded_stays_excluded(self):
        save(self.db, [it()], NOW)
        mark(self.db, self.all()[0]['id'], hidden=1)
        save(self.db, [it(due='2027-01-10'), it(source='b', url='https://b.kr/9', due='2027-01-10')], NOW)
        self.assertEqual([r['hidden'] for r in self.all()], [1])

    def test_unreadable_due_does_not_erase_known_due(self):
        save(self.db, [it()], NOW)
        save(self.db, [it(due_type='unknown', due=None)], NOW)
        self.assertEqual(self.all()[0]['due'], '2026-12-30')

    def test_same_notice_from_two_sources(self):
        save(self.db, [it()], NOW)
        save(self.db, [it(source='b', org='가기관 본부', url='https://b.kr/9', title='「2027년 시험 지원사업」 모집공고',
                          due='2026-12-30T18:00')], NOW)
        r = self.all()
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]['due'], '2026-12-30T18:00')
        self.assertEqual([a['org'] for a in r[0]['also']], ['가기관 본부'])
        mark(self.db, r[0]['id'], star=1)
        mark(self.db, r[0]['id'], star=0)
        self.assertEqual(self.all()[0]['star'], 0)

    def test_different_round_stays_apart(self):
        save(self.db, [it(title='바른동행 3차'), it(title='바른동행 4차', url='https://a.kr/2')], NOW)
        self.assertEqual(len(self.all()), 2)

    def test_my_due_and_my_kind_win(self):
        save(self.db, [it(due_type='unknown', due=None)], NOW)
        i = self.all()[0]['id']
        mark(self.db, i, my_due='2026-12-20', my_kind='event')
        save(self.db, [it(due_type='unknown', due=None)], NOW)
        r = self.all()[0]
        self.assertEqual((r['due_type'], r['due'], r['kind']), ('date', '2026-12-20', 'event'))

    def test_ended_notice_leaves_unless_marked(self):
        save(self.db, [it(due='2026-12-10'), it(url='https://a.kr/2', title='오늘 마감', due='2026-12-11'),
                       it(url='https://a.kr/3', title='오늘 아침 마감', due='2026-12-11T08:00')], NOW)
        self.assertEqual([r['title'] for r in self.all()], ['오늘 마감'])
        mark(self.db, 1, applied=1)
        self.assertEqual({r['title']: r['ended'] for r in self.all()}, {'오늘 마감': False, '2027년 시험 지원사업 모집 공고': True})

    def test_same_title_from_different_places_stays_apart(self):
        save(self.db, [it(org='부산대', region='부산'), it(org='서울대', region='서울', url='https://a.kr/2')], NOW)
        self.assertEqual(len(self.all()), 2)
        save(self.db, [it(source='b', org='제주대', region='제주', url='https://b.kr/1')], NOW)
        self.assertEqual(len(self.all()), 3)

    def test_kised_and_its_portal_are_one(self):
        save(self.db, [Item('kised', '창업진흥원', '팁스 창업기업 공고', 'a', 'gov', 'date', due='2026-12-31T18:00'),
                       Item('kstartup', '중소벤처기업부 장관', '팁스 창업기업 공고', 'b', 'gov', 'date', due='2026-12-31', region='전국', target='업력 7년 미만')], NOW)
        one, = items(self.db, NOW)
        self.assertEqual((one['due'], one['region'], one['target']), ('2026-12-31T18:00', '전국', '업력 7년 미만'))

    def test_two_memos_never_merge(self):
        save(self.db, [it(due='2026-12-30'), it(source='b', url='https://b.kr/1', due='2026-12-29')], NOW)
        mark(self.db, 1, memo='하나')
        mark(self.db, 2, memo='둘')
        save(self.db, [it(source='b', url='https://b.kr/1', due='2026-12-30')], NOW)
        self.assertEqual({r['memo'] for r in self.all()}, {'하나', '둘'})

    def test_hand_written_things_never_disappear(self):
        save(self.db, [it(due_type='unknown', due=None), it(url='https://a.kr/2', title='지난 공고', due='2026-12-01')], NOW)
        mark(self.db, 1, my_due='2026-12-03')
        mark(self.db, 2, memo='내년에 다시')
        self.assertEqual([(r['id'], r['ended']) for r in self.all()], [(1, True), (2, True)])

    def test_old_unknown_notice_is_kept_but_marked_old(self):
        save(self.db, [it(due_type='unknown', due=None, posted='2026-09-01')], NOW)
        self.assertTrue(self.all()[0]['old'])

    def test_each_company_has_its_own_marks(self):
        save(self.db, [it(), it(url='https://a.kr/2', title='마감 모름', due_type='unknown', due=None)], NOW)
        other = save_company(self.db, {'name': '둘째'})
        mark(self.db, 1, applied=1, memo='첫째 메모')
        mark(self.db, 1, other, star=1)
        mark(self.db, 2, other, my_due='2026-12-20')
        see = lambda c: [(r['star'], r['applied'], r['memo'], r['due']) for r in items(self.db, NOW, c)]
        self.assertEqual(see(1), [(0, 1, '첫째 메모', '2026-12-30'), (0, 0, '', '2026-12-20')])  # 마감일은 공고의 사실이라 함께 쓴다
        self.assertEqual(see(other), [(1, 0, '', '2026-12-30'), (0, 0, '', '2026-12-20')])
        drop_company(self.db, other)
        self.assertEqual([c['id'] for c in companies(self.db)], [1])
        self.assertEqual(see(1)[1][3], '2026-12-20')
        with self.assertRaises(ValueError):
            drop_company(self.db, 1)
        self.assertEqual(save_company(self.db, {'name': '셋째'}), other + 1)  # 지운 번호를 다시 쓰지 않는다

    def test_old_marks_move_to_first_company(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE mark (item_id INTEGER PRIMARY KEY, star INTEGER, applied INTEGER, hidden INTEGER, memo TEXT, my_due TEXT, my_kind TEXT)")
        db.execute("INSERT INTO mark VALUES (1, 1, 0, 0, '예전 메모', '2026-12-25', '')")
        db.commit()
        prepare(db)
        prepare(db)
        save(db, [it(due_type='unknown', due=None)], NOW)
        r = items(db, NOW)[0]
        self.assertEqual((r['star'], r['memo'], r['due']), (1, '예전 메모', '2026-12-25'))

    def test_rejects_unknown_mark(self):
        save(self.db, [it()], NOW)
        with self.assertRaises(ValueError):
            mark(self.db, 1, title='x')
        with self.assertRaises(KeyError):
            mark(self.db, 99, star=1)

    def test_status_remembers_last_success(self):
        log_run(self.db, 'a', '2026-12-10T09:00', True, 7, '')
        log_run(self.db, 'a', NOW, False, 0, '접속 안 됨')
        s = source_status(self.db)['a']
        self.assertEqual((s['ok'], s['last_ok'], s['last_count'], s['error']), (False, '2026-12-10T09:00', 7, '접속 안 됨'))


if __name__ == '__main__':
    unittest.main()
