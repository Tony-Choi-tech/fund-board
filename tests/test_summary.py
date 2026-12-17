import copy
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as Made
from unittest import mock

import anthropic

from app import summary
from app.store import Item, companies, mark, open_db, save, save_company

AT = '2026-12-17T09:00'
BODY = '''신청기간 2026.12.18(금) 18:00 까지
신청대상 창업 7년 이내 기업. 본사가 부산인 곳만 모집
지원내용 기업당 최대 1,000만원 지원
참가비 30만원은 기업이 부담
문의처 혁신팀 051-640-3386'''
PAGE = ('<div id="contentViewHtml">' + BODY.replace('\n', '<br>') + '<p>' + '안내 ' * 150 + '</p>'
        '<div class="copy_right_wrap">공공누리 제1유형</div></div>')
ANSWER = {
    'line': '자금을 지원함', 'papers': ['사업자등록증'], 'how': '온라인 접수', 'contact': '혁신팀 051-640-3386', 'due_date': '2026-12-18',
    'short': {'who': '창업 7년 이내', 'area': '부산만', 'gives': '최대 1000만원', 'pays': '참가비 30만원'},
    'who': {'text': '창업 7년 이내이고 본사가 부산인 기업', 'quotes': ['창업 7년 이내 기업', '본사가 부산인 곳만']},
    'area': {'only': ['부산'], 'text': '본사가 부산', 'quotes': ['본사가 부산인 곳만']},
    'gives': {'text': '최대 1000만원', 'quotes': ['최대 1,000만원 지원']},
    'until': {'text': '12월 18일 18:00', 'quotes': ['2026.12.18(금)  18:00']},
    'pays': {'kind': '있음', 'text': '참가비 30만원', 'quotes': ['참가비 30만원은 기업이 부담']},
    'team': {'kind': '확인 필요', 'text': '공고 본문에 없음', 'quotes': []},
    'caution': {'text': '본사가 부산이어야 함', 'quotes': ['본사가 부산인 곳만 모집']},
    'watch': [{'text': '참가비가 있음', 'quotes': ['참가비 30만원']}]}


def client(answer=ANSWER, stop='end_turn', out=1000):
    usage = Made(input_tokens=5000, output_tokens=out, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    reply = Made(stop_reason=stop, content=[Made(type='thinking'), Made(type='text', text=json.dumps(answer))], usage=usage)
    return Made(messages=Made(create=mock.Mock(return_value=reply)))


def notice(n=1, **more):
    return {'url': f'https://k/{n}', 'title': f'공고 {n}', 'org': '기관', 'due': '2026-12-18', 'source': 'kstartup', **more}


class Body(unittest.TestCase):
    def test_reads_text_and_drops_the_licence_line(self):
        text = summary.kstartup_body(PAGE)
        self.assertIn('기업당 최대 1,000만원 지원', text)
        self.assertNotIn('공공누리', text)

    def test_refuses_other_licences_and_missing_body(self):
        for page in (PAGE.replace('제1유형', '제3유형'), PAGE.replace('copy_right_wrap', 'x'), '<p>점검 중</p>'):
            with self.assertRaises(ValueError):
                summary.kstartup_body(page)


class Check(unittest.TestCase):
    def checked(self, **change):
        return summary.check({**copy.deepcopy(ANSWER), **change}, BODY, '2026-12-18T18:00')

    def test_good_answer_stays(self):
        self.assertEqual(self.checked(), {**ANSWER, 'doubt': {}, 'due_time': '18:00', 'due_differs': False})

    def test_made_up_quote_is_not_trusted(self):
        self.assertEqual(self.checked(gives={'text': '무료 교육', 'quotes': ['무료 교육 제공']})['gives']['text'], '원문 확인')

    def test_number_missing_from_the_quote_is_not_trusted(self):
        self.assertEqual(self.checked(gives={'text': '최대 5000만원', 'quotes': ['최대 1,000만원 지원']})['gives']['text'], '원문 확인')

    def test_short_quote_counts_only_beside_a_longer_one(self):
        fact = lambda *quotes: self.checked(who={'text': '부산 기업', 'quotes': [*quotes]})
        self.assertEqual(fact('본사가 부산인 곳만', '기업')['who']['text'], '부산 기업')
        self.assertEqual(fact('기업')['who']['text'], '원문 확인')
        self.assertEqual(fact('기업')['doubt']['who']['quotes'], ['기업'])

    def test_number_inside_a_name_needs_no_proof_but_money_does(self):
        body = '2인실 이용료 1,632,000원. 3년 이내. 500만원 지원. 이용료는 선납'
        fact = lambda text: summary.proven({'text': text, 'quotes': ['이용료 1,632,000원']}, body)
        self.assertTrue(fact('2인실은 1,632,000원'))
        for text in ('3년 이내', '500만원 지원', '4인실은 1,632,000원'):
            self.assertFalse(fact(text), text)

    def test_unsure_without_quotes_reads_as_not_stated(self):
        self.assertEqual(self.checked(team={'kind': '확인 필요', 'text': '분명하지 않음', 'quotes': []})['team']['text'], '공고 본문에 없음')

    def test_short_words_never_say_more_than_the_checked_text(self):
        short = {'who': '창업 3년 이내', 'area': '부산만', 'gives': '최대 1000만원', 'pays': '없음'}
        got = self.checked(short=short, pays={'kind': '없음', 'text': '내는 돈 없음', 'quotes': []})
        self.assertEqual(got['short'], {'who': ANSWER['who']['text'], 'area': '부산만', 'gives': '최대 1000만원', 'pays': '원문 확인'})

    def test_due_time_is_the_one_beside_the_due_date(self):
        until = {'text': '2026.12.17 13시까지', 'quotes': ['2026.12.04(금) 17:00 ~ 2026.12.17(목) 13:00']}
        answer = {**copy.deepcopy(ANSWER), 'until': until, 'due_date': '2026-12-17'}
        self.assertEqual(summary.check(answer, until['quotes'][0], '2026-12-17')['due_time'], '13:00')

    def test_region_column_value_is_proof(self):
        fact = {'text': '지역 칸에 전국으로만 적힘', 'quotes': ['전국']}
        self.assertTrue(summary.proven(fact, '업력\n전체\n지역\n전국\n대상'))
        self.assertFalse(summary.proven(fact, '전국 어디서나 보는 행사'))

    def test_region_limit_needs_proof(self):
        self.assertEqual(self.checked()['area']['only'], ['부산'])
        self.assertEqual(self.checked(area={'only': ['대구'], 'text': '대구만', 'quotes': ['대구 기업만']})['area'], {'only': [], 'text': '원문 확인', 'quotes': []})

    def test_choice_without_proof_becomes_unsure(self):
        self.assertEqual(self.checked(pays={'kind': '없음', 'text': '내는 돈 없음', 'quotes': []})['pays'], {'kind': '확인 필요', 'text': '원문 확인', 'quotes': []})

    def test_other_fields(self):
        got = self.checked(watch=[{'text': '지어냄', 'quotes': ['없는 문장임']}], contact='혁신팀 051-640-9999', due_date='2026-12-20')
        self.assertEqual((got['watch'], got['contact'], got['due_differs']), ([], '원문 확인', True))


class Run(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.file = Path(box.name) / 's.json'

    def run_(self, chosen, ai, read=lambda url: PAGE):
        self.stopped = summary.run(chosen, self.file, ai, AT, read)[1]
        return summary.load(self.file)

    def test_short_years_and_names_with_numbers_are_not_new_numbers(self):
        body = '트랙1은 신진연구자만 참여 가능. 접수는 ’27. 1. 6.(수) 17:00까지. 상금 최대3백만원'
        fact = lambda text, quote: {'text': text, 'quotes': [quote]}
        self.assertTrue(summary.proven(fact('2027년 1월 6일 17:00까지', '’27. 1. 6.(수) 17:00까지'), body))
        self.assertTrue(summary.proven(fact('트랙1은 신진연구자만', '신진연구자만 참여 가능'), body))
        self.assertFalse(summary.proven(fact('트랙2는 신진연구자만', '신진연구자만 참여 가능'), body))
        self.assertFalse(summary.proven(fact('상금 최대3백만원', '신진연구자만 참여 가능'), body))
        self.assertFalse(summary.proven(fact('2028년 1월 6일까지', '’27. 1. 6.(수) 17:00까지'), body))

    def test_reads_the_notice_file_of_other_sources(self):
        box = io.BytesIO()
        with zipfile.ZipFile(box, 'w') as z:
            z.writestr('Contents/section0.xml', ''.join(f'<hp:p><hp:run><hp:t>{line}</hp:t></hp:run></hp:p>' for line in (BODY + '\n&lt;안내&gt; ' + '글 ' * 150).split('\n')))
        files = {'https://f/1': box.getvalue(), 'https://f/2': b'\x89PNG\r\n\x1a\n\xff', 'https://f/4': b'\xd0\xcf\x11\xe0hwp'}
        chosen = [{**notice(n), 'source': 'bizinfo', 'region': '부산', 'due_text': '2026-12-18', 'summary': '소개 글'} for n in (1, 2, 3, 4)]
        with mock.patch('app.summary.fetch_bytes', lambda url, limit: files[url]):
            bodies, _ = summary.run(chosen, self.file, client(), AT, papers={'https://k/1': ['https://f/1'], 'https://k/2': ['https://f/2'], 'https://k/4': ['https://f/4']})
        done = summary.load(self.file)['items']
        self.assertTrue(bodies['https://k/1'].startswith('지역 부산\n접수 기간 2026-12-18\n소개 글\n신청기간 2026.12.18(금) 18:00 까지\n'), bodies)
        self.assertIn('<안내>', bodies['https://k/1'])
        self.assertIn('line', done['https://k/1'])
        self.assertEqual((done['https://k/2']['fails'], done['https://k/2']['picture']), (1, True))  # 그림 파일
        self.assertFalse(done['https://k/4']['picture'])  # 옛 한글 파일은 그림이 아니다
        self.assertNotIn('https://k/3', done)  # 목록을 못 받은 공고는 실패로 세지 않고 다음에 한다

    def test_saves_summary_and_spending(self):
        doc = self.run_([notice(1), notice(2)], client())
        self.assertEqual(doc['items']['https://k/1']['line'], '자금을 지원함')
        self.assertAlmostEqual(doc['spent']['2026-12'], 2 * (5000 * 4 + 1000 * 20) / 1e6)

    def test_stops_before_the_month_passes_30_dollars(self):
        summary.keep(self.file, {'spent': {'2026-12': 29.95}, 'items': {}})
        ai = client()
        self.run_([notice()], ai)
        self.assertIn('30달러', self.stopped)
        ai.messages.create.assert_not_called()

    def test_a_new_month_starts_again(self):
        summary.keep(self.file, {'spent': {'2026-11': 30}, 'items': {}})
        self.assertIn('line', self.run_([notice()], client())['items']['https://k/1'])

    def test_unfinished_answer_costs_money_and_counts_as_a_failure(self):
        doc = self.run_([notice()], client(stop='max_tokens'))
        self.assertEqual(doc['items']['https://k/1']['fails'], 1)
        self.assertGreater(doc['spent']['2026-12'], 0)
        self.assertEqual(self.run_([notice()], client(stop='refusal'))['items']['https://k/1']['fails'], 2)

    def test_one_broken_page_does_not_stop_the_rest(self):
        doc = self.run_([notice(1), notice(2)], client(), lambda url: '' if url.endswith('1') else PAGE)
        self.assertNotIn('line', doc['items']['https://k/1'])
        self.assertIn('line', doc['items']['https://k/2'])

    def test_running_out_of_credit_stops_without_blaming_the_notice(self):
        ai = client()
        ai.messages.create.side_effect = anthropic.BadRequestError('credit balance is too low', response=mock.Mock(status_code=400), body=None)
        doc = self.run_([notice(1), notice(2)], ai)
        self.assertEqual((doc['items'], ai.messages.create.call_count), ({}, 1))
        self.assertIn('credit', self.stopped)

    def test_page_shows_text_only(self):
        doc = self.run_([notice()], client({**ANSWER, 'line': '<script>나쁨</script>'}))
        self.assertNotIn('<script>나쁨', summary.compare_page(doc, {'https://k/1': BODY}))


class Choose(unittest.TestCase):
    def test_only_open_wanted_and_not_yet_done(self):
        with tempfile.TemporaryDirectory() as box:
            path = Path(box) / 'b.sqlite3'
            one = lambda n, source='kstartup', title='', **more: Item(source, '기관', title or f'모집 {n}', f'https://k/{n}', 'gov', 'date', **{'due': '2026-12-20', **more})
            with closing(open_db(path)) as db:
                save_company(db, {'name': '가', 'region': '서울'}, companies(db)[0]['id'])
                for source, found in (('kstartup', [one(1), one(2), one(3, due='2026-12-01'), one(4, title='[부산] 모집'), one(5, due='2026-12-19'), one(6), one(7)]), ('bizinfo', [one(8, 'bizinfo')]), ('nipa', [one(9, 'nipa')])):
                    save(db, found, AT)
                ids = {r['url']: r['id'] for r in db.execute('SELECT id, url FROM item')}
                mark(db, ids['https://k/2'], companies(db)[0]['id'], hidden=1)
            done = {'https://k/6': {'title': '모집 6', 'due': '2026-12-20', 'line': '함'}, 'https://k/7': {'title': '옛 제목', 'due': '2026-12-20', 'line': '함'}}
            self.assertEqual([i['url'][-1] for i in summary.choose(path, done, AT)], ['5', '1', '7', '8'])


if __name__ == '__main__':
    unittest.main()
