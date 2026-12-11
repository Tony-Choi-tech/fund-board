import unittest
from datetime import date

from app.dates import due_in, parse_due, title_key

T = date(2026, 12, 11)


class ParseDue(unittest.TestCase):
    def check(self, text, kind, start=None, due=None):
        self.assertEqual(parse_due(text, T), (kind, start, due), text)

    def test_ranges(self):
        self.check('2026-12-07 ~ 2026-12-30', 'date', '2026-12-07', '2026-12-30')
        self.check('2026. 12. 07 ~ 2026. 12. 30', 'date', '2026-12-07', '2026-12-30')
        self.check('신청기간 : 2026-11-19 11:00 ~ 2026-11-24 15:00', 'date', '2026-11-19T11:00', '2026-11-24T15:00')
        self.check('2026. 12. 7. (월) ~ 2027. 1. 5. (화) 23:59', 'date', '2026-12-07', '2027-01-05T23:59')
        self.check('12월 7일 (월) ~ 12월 31일 (목)', 'date', '2026-12-07', '2026-12-31')
        self.check('2026.12.20 ~ 1.5', 'date', '2026-12-20', '2027-01-05')

    def test_only_end(self):
        self.check("수행기관 모집 공고(~'27. 1. 4.(월) 14시까지)", 'date', None, '2027-01-04T14:00')
        self.check('공모전(~12.11(금),연장)', 'date', None, '2026-12-11')
        self.check('공모전(~1.5)', 'date', None, '2027-01-05')
        self.check('공모전(~12.5)', 'date', None, '2026-12-05')
        self.check('2026년 12월 31일 오후 9시까지', 'date', None, '2026-12-31T21:00')
        self.check('마감일자 : 2026-12-31 23:59:00', 'date', None, '2026-12-31T23:59')
        self.check('12월 31일(목) 24:00 마감', 'date', None, '2026-12-31T23:59')

    def test_without_date(self):
        for t in ('예산 소진시까지', '예산 소진 시', '선착순 접수', '모집 완료시', '모집 마감시'):
            self.check(t, 'quick')
        for t in ('상시 접수', '수시 접수', '상시모집'):
            self.check(t, 'always')

    def test_never_guess(self):
        for t in ('', '추후 공지', '세부사업별 상이', '~ 2026-13-40', '2026.12.15 개최',
                  '1차 ~12.15 / 2차 ~12.30', '기업 1~5개사'):
            self.check(t, 'unknown')


class Doubtful(unittest.TestCase):
    """틀린 마감일을 보여 주느니 모른다고 한다."""
    def check(self, text, day, kind, start=None, due=None):
        self.assertEqual(parse_due(text, date.fromisoformat(day)), (kind, start, due), text)

    def test_year_goes_back_after_new_year(self):
        self.check('12월 31일(목) 23:59 마감', '2027-01-01', 'date', None, '2026-12-31T23:59')
        self.check('11.1 ~ 12.31', '2027-01-01', 'date', '2026-11-01', '2026-12-31')
        self.check('12.20 ~ 1.10', '2026-12-11', 'date', '2026-12-20', '2027-01-10')
        self.check('11.20 ~ 2027.1.10', '2026-12-11', 'date', '2026-11-20', '2027-01-10')

    def test_weekday_that_fits_no_year_is_unknown(self):
        self.check('12월 31일(월)까지', '2026-12-11', 'unknown')

    def test_amounts_are_not_dates(self):
        for t in ('(~1.5억원) 지원 모집 공고', '투자유치 1.5~3.5억원 기업 모집', '성장률 (~3.5%)', '업력 1.5~3.5년'):
            self.check(t, '2026-12-11', 'unknown')

    def test_changed_date_after_range(self):
        self.check('(12.8 ~ 12.15 → 12.22 연장)', '2026-12-11', 'unknown')
        self.check('접수 12.8 ~ 12.15, 발표 12.22', '2026-12-11', 'date', '2026-12-08', '2026-12-15')


class LongText(unittest.TestCase):
    """공고문 전체에서 접수 기간 줄을 찾는다."""
    def check(self, texts, kind, due=None):
        got = due_in(texts, T)
        self.assertEqual((got[0], got[2]), (kind, due), texts)

    def test_line_shapes(self):
        self.check(['1. 개요\n○ (접수기간) 2026. 12. 4.(금) ~ 2027. 1. 4.(월), 14시까지\n끝'], 'date', '2027-01-04T14:00')
        self.check(['| 신청 기간 | 2026.12.4(금) ~ 2026.12.28.(월) 12:00까지 |'], 'date', '2026-12-28T12:00')
        self.check(['**(참가신청 기간)** ’26.12.11.(금) 13:00 ~ ’27.1.7.(목) 18:00'], 'date', '2027-01-07T18:00')

    def test_contents_page_is_not_a_date(self):
        self.check(['5. 신청기간 및 신청 시 유의사항 96. 선정평가 117. 기타사항 138.'], 'unknown')

    def test_several_deadlines_are_left_to_a_person(self):
        self.check(['접수마감 (상반기) ~ 2027.1.12.(화) 17:00 마감 (하반기) ~ 2027.6.2.(수) 17:00 마감\n'
                    '접수마감 : (하반기) ~ 2027.3.8.(월) 17:00 마감'], 'unknown')
        self.check(['접수기간 : 2026.12.1. ~ 2026.12.20.', '접수기간 : 2026.12.1. ~ 2026.12.27.'], 'unknown')

    def test_day_before_the_deadline_is_not_the_deadline(self):
        self.check(['신청마감 전일(2026.12.20.)까지 종료되는 경우 신청 가능'], 'unknown')


class TitleKey(unittest.TestCase):
    def test_same_notice(self):
        self.assertEqual(title_key('2027년 창업중심대학 신규 주관기관 모집공고'),
                         title_key('「2027년 창업중심대학」 신규 주관기관 모집 공고'))

    def test_round_and_region_stay(self):
        self.assertNotEqual(title_key('바른동행 3차 모집'), title_key('바른동행 4차 모집'))
        self.assertNotEqual(title_key('[경남] 원스톱 지원센터'), title_key('[전북] 원스톱 지원센터'))


if __name__ == '__main__':
    unittest.main()
