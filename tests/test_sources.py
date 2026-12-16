import json
import unittest
from datetime import date

from app.dates import due_in
from app.sources import SOURCES, labelled, read_page, sort_kind

T = date(2026, 12, 11)
BY_ID = {s.id: s for s in SOURCES}


def parse(source_id, page, url=None):
    s = BY_ID[source_id]
    return s.parse(s, page, url or s.home, T)


class Boards(unittest.TestCase):
    def one(self, source_id, page):
        got = parse(source_id, page)
        self.assertEqual(len(got), 1)
        return got[0]

    def test_nipa(self):
        i = self.one('nipa', '''<table><tr><th>제목</th></tr><tr><td>1</td><td><a href="/home/2-2/17006"><!-- x -->
            GPU 지원 사업 모집 공고</a><span>신청기간 : 2026-11-19 11:00 ~ 2026-12-24 15:00</span></td>
            <td>담당자</td><td><span>2026-11-19</span></td></tr></table>''')
        self.assertEqual((i.title, i.url, i.due, i.posted, i.kind),
                         ('GPU 지원 사업 모집 공고', 'https://www.nipa.kr/home/2-2/17006', '2026-12-24T15:00', '2026-11-19', 'gov'))
        self.assertNotIn('담당자', repr(i))

    def test_sba(self):
        i = self.one('sba', '''<table><tr class="grid_list tbody"><td onclick="location.href='PostingDetail.aspx?p=0&amp;mid=ab-1'"></td>
            <td><a class="posting"><span>전시회 참가기업 모집</span></a></td><td>2026-12-03 ~ 2026-12-15</td></tr></table>''')
        self.assertEqual((i.title, i.url, i.due), ('전시회 참가기업 모집',
                         'https://www.sba.seoul.kr/Pages/BusinessApply/PostingDetail.aspx?p=0&mid=ab-1', '2026-12-15'))
        with self.assertRaisesRegex(ValueError, '사이트 점검 중'):
            parse('sba', '<pre>사이트 점검 중입니다.</pre>')

    def test_kised(self):
        i = self.one('kised', '''<ul><li><a href="https://www.k-startup.go.kr/x.do?schM=view&amp;pbancSn=9"><b class="ls_tit">창업 모집 공고</b></a>
            <dl><dt>기관명 :</dt><dd>창업진흥원</dd><dt>마감일자 :</dt><dd>2026-12-31 23:59:00</dd></dl></li></ul>''')
        self.assertEqual((i.url, i.due), ('https://www.k-startup.go.kr/x.do?schM=view&pbancSn=9', '2026-12-31T23:59'))

    def test_moel(self):
        row = """<tr><td aria-label="제목"><strong><a class="ellipsis" href="/news/notice/noticeView.do?bbs_seq={0}" title="{1}">[공고]
            {1}</a></strong></td><td aria-label="담당부서">담당과</td><td aria-label="등록일">2026.12.04</td></tr>"""
        page = lambda *titles: '<table>' + ''.join(row.format(n, t) for n, t in enumerate(titles)) + '</table>'
        got = parse('moel', page('2027년 K-뉴딜아카데미 사업 참여기업(아카데미) 모집 공고', '2026년 고용창출장려금 및 고용안정장려금 사업 공고',
                                 '2027년 청년 AI 첫 일자리 경력지원 사업 설명회 개최 안내', '2026년 청년일자리도약장려금 사업운영 지침 일부 개정 안내'))
        self.assertEqual([(i.kind, i.due_type) for i in got], [('gov', 'unknown'), ('gov', 'unknown'), ('event', 'unknown'), ('news', 'none')])
        self.assertEqual((got[0].title, got[0].url, got[0].posted), ('2027년 K-뉴딜아카데미 사업 참여기업(아카데미) 모집 공고',
                         'https://www.moel.go.kr/news/notice/noticeView.do?bbs_seq=0', '2026-12-04'))
        self.assertEqual(parse('moel', page('민간자격 등록폐지', '청년일자리도약장려금 사업 민간위탁 운영기관 모집 공고', '대학일자리플러스센터 등 사업 설명회 개최 안내',
                                            '한국산업안전보건공단 임원 모집 공고', '지역산업맞춤형 일자리 지원사업 자치단체 공모')), [])
        with self.assertRaises(ValueError):
            parse('moel', '<html>점검 중</html>')
        view = """<!-- 주석 --> <!DOCTYPE html><html><div class="board_view_wrap"><li><strong>등록일</strong> 2026-12-04</li><div class="b_content">
            모집 공고<br/>ㅇ(접수기간) '26.12.4.~'27.1.8. 18시까지<br/>ㅇ(접수방법) 이메일</div></div></html>"""
        self.assertEqual(due_in([labelled(view)], T)[:3], ('date', '2026-12-04', '2027-01-08T18:00'))

    def test_kisa(self):
        got = parse('kisa', '''<table><tr><td>공지</td><td class="sbj"><a href="/401/form?postSeq=3814&amp;page=1">수행기관 모집 공고(~'27. 1. 4.(월) 14시까지)</a></td>
            <td class="date">2026-12-04</td></tr><tr><td>2</td><td class="sbj"><a href="/401/form?postSeq=1&amp;page=1">공모전 결과 발표</a></td><td class="date">2026-11-30</td></tr></table>''')
        self.assertEqual((got[0].url, got[0].due, got[0].posted), ('https://www.kisa.or.kr/401/form?postSeq=3814', '2027-01-04T14:00', '2026-12-04'))
        self.assertEqual((got[1].kind, got[1].due_type), ('news', 'none'))

    def test_fintech(self):
        row = """<tr><td class="first"><span class="notice">공지</span></td><td class="txtl title"><a href="javascript:contentsView('{0}')">{1}</a></td>
            <td><a href="javascript:contentsView('{0}')">{2}</a></td><td>{3}</td><td>10</td></tr>"""
        page = '<table><tbody>' + ''.join(row.format(*x) for x in (
            ('a1', '[공고] 핀테크 큐브기업 수시모집 공고', '2026. 12. 4.(금) ~ 2026. 12. 14.(월)', '2026-12-04'),
            ('b2', '[공고] 핀테크 멘토링 프로그램 멘티 모집', '2026.4.1.(수)~예산 소진 시', '2026-03-26'),
            ('c3', '(모집 마감) D-테스트베드 참여자 모집 공고', '2026.8.12.(수)~2026.9.8.(화)', '2026-08-11'),
            ('d4', '[공고] 핀테크 멘토 모집(마감)', '2026.3.23.(월)~예산 소진 시', '2026-03-20'))) + '</tbody></table>'
        got = parse('fintech', page)
        self.assertEqual([(i.url[-14:], i.due_type, i.due, i.posted) for i in got],
                         [('contents_id=a1', 'date', '2026-12-14', '2026-12-04'), ('contents_id=b2', 'quick', None, '2026-03-26')])

    def test_iris(self):
        row = """<li><span class="inst_title">과학기술정보통신부 &gt; 한국연구재단</span><strong class="title"><a href="" onclick="f_bsnsAncmBtinSituListForm_view('{}','ancmPre'); return false;">{}</a></strong>
            <div class="etc_info"><span><em>공고번호 :</em>제2026-1호</span><span class="ancmDe"><em>공고일자 :</em>2026-12-10</span></div></li>"""
        i = self.one('iris', '<ul>' + row.format('025237', '국산양자컴퓨터 그랜드제조챌린지사업') + row.format('025038', 'TEST') + '</ul>')
        view = 'https://www.iris.go.kr/contents/retrieveBsnsAncmView.do?ancmId=025237&ancmPrg=ancmIng'
        self.assertEqual((i.org, i.url, i.docs, i.kind, i.due_type, i.posted),
                         ('과학기술정보통신부 > 한국연구재단', view, [view], 'gov', 'unknown', '2026-12-10'))

    def test_kvic(self):
        i = self.one('kvic', '''<table><tr><td>1140</td><td><strong>[출자계획]</strong></td><td></td><td><a href="javascript:board_view(5248);">모펀드 출자사업 계획 공고</a></td><td>2026-11-20</td></tr></table>''')
        self.assertEqual((i.title, i.url, i.kind, i.due_type), ('[출자계획] 모펀드 출자사업 계획 공고',
                         'https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice?id=5248', 'news', 'none'))

    def test_maru(self):
        got = parse('maru', '''<table class="news-table"><tr><td>364</td><td><a href="https://asan-nanum.org/notice/a/">[모집] MARU 배치 스타트업 모집 (~12.28. 오후 1시)</a></td><td>2026.12.04</td></tr>
            <tr><td>363</td><td><a href="https://asan-nanum.org/notice/b/">[채용] 인턴 채용 (~1.6.)</a></td><td>2026.12.07</td></tr></table>''')
        self.assertEqual((got[0].kind, got[0].due), ('invest', '2026-12-28T13:00'))


    def test_year_comes_from_posted_day(self):
        i = self.one('maru', '''<table class="news-table"><tr><td>1</td><td><a href="https://asan-nanum.org/notice/a/">스타트업 모집 (~8.28.)</a></td><td>2026.08.04</td></tr></table>''')
        self.assertEqual(i.due, '2026-08-28')


class InvestorPages(unittest.TestCase):
    def one(self, source_id, text):
        return parse(source_id, f'<body><script>1~2</script>{text}</body>')[0]

    def test_sparkclaw(self):
        i = self.one('sparkclaw', 'Cohort 02 · 12월 31일(목) 23:59 마감 SparkClaw 2기 지원서 접수 중입니다. 1월 4일 (월) ~ 1월 15일 (금) 서류 심사')
        self.assertEqual((i.title, i.due, i.kind), ('스파크클로 2기 모집', '2026-12-31T23:59', 'invest'))
        self.assertTrue(i.url.endswith('#2'))

    def test_primer(self):
        i = self.one('primer', '배치 30기 Application Period 2026년 12월 1일(화) 오전 9시 ~ 12월 31일(목) 오후 9시')
        self.assertEqual((i.title, i.start, i.due), ('프라이머 배치 30기 모집', '2026-12-01T09:00', '2026-12-31T21:00'))

    def test_round_over_waits_for_next(self):
        i = self.one('kiaac', '바른동행 2026 4차 모집 10.27~11.5 한국투자액셀러레이터')
        self.assertEqual((i.title, i.due_type), ('바른동행 다음 모집 대기', 'none'))
        self.assertIn('11-05', i.summary)

    def test_next_round(self):
        i = self.one('kiaac', '바른동행 2027 1차 모집 1.12~1.26 한국투자액셀러레이터')
        self.assertEqual((i.title, i.due), ('바른동행 2027 1차 모집', '2027-01-26'))

    def test_always_open(self):
        self.assertEqual(self.one('kakao', '사업계획서를 제출할 수 있습니다. 접수하기').due_type, 'always')

    def test_changed_page_is_a_failure(self):
        for s in ('kakao', 'sparkclaw', 'primer', 'kiaac', 'sparklabs'):
            with self.assertRaises(ValueError, msg=s):
                parse(s, '<body>점검 중</body>')


class Feeds(unittest.TestCase):
    def test_only_recruiting_titles(self):
        got = parse('wowtale', '''<?xml version="1.0"?><rss><channel><title>와우테일</title>
            <item><title>스파크랩, 배치 28기 모집</title><link>https://wowtale.net/1/?utm_source=rss</link><pubDate>Thu, 10 Dec 2026 23:37:41 +0000</pubDate></item>
            <item><title>가나다, 시리즈A 투자유치</title><link>https://wowtale.net/2/</link><pubDate>Thu, 10 Dec 2026 23:37:41 +0000</pubDate></item></channel></rss>''')
        self.assertEqual([(i.title, i.url, i.posted, i.kind) for i in got],
                         [('스파크랩, 배치 28기 모집', 'https://wowtale.net/1/', '2026-12-11', 'news')])


class PublicApis(unittest.TestCase):
    """공식 명세에 적힌 항목 이름으로 만든 견본. 실제 응답과도 대조함(2026-12-11)."""

    def test_kstartup(self):
        i = parse('kstartup', json.dumps({'data': [{
            'biz_pbanc_nm': '창업도약패키지', 'pbanc_ntrp_nm': '창업진흥원', 'supt_regin': '전국', 'aply_trgt_ctnt': '7년 이내',
            'pbanc_rcpt_bgng_dt': '20261201', 'pbanc_rcpt_end_dt': '20261231', 'detl_pg_url': 'www.k-startup.go.kr/a?pbancSn=1', 'pbanc_ctnt': '가' * 500}]}))[0]
        self.assertEqual((i.start, i.due, i.url), ('2026-12-01', '2026-12-31', 'https://www.k-startup.go.kr/a?pbancSn=1'))
        self.assertLessEqual(len(i.summary), 200)

    def test_kstartup_who_may_apply(self):
        def target(years, who):
            return parse('kstartup', json.dumps({'data': [{'biz_pbanc_nm': '공고', 'detl_pg_url': 'k/1', 'biz_enyy': years, 'aply_trgt': who, 'aply_trgt_ctnt': '설명'}]}))[0].target
        self.assertEqual(target('예비창업자,1년미만,7년미만', '일반인,일반기업'), '업력 7년 미만 / 설명')
        self.assertEqual(target('예비창업자', '대학생,일반인'), '예비 창업자만 / 개인, 학교만 / 설명')
        self.assertEqual(target('10년미만', '일반기업,1인 창조기업'), '업력 10년 미만 / 기업만 / 설명')
        self.assertEqual(target(None, None), '설명')

    def test_bizinfo(self):
        page = json.dumps({'response': {'body': {'items': {'item': [
            {'pblancNm': '[강원] 창업 지원', 'pblancUrl': 'https://www.bizinfo.go.kr/a', 'excInsttNm': '강원원', 'reqstBeginEndDe': '예산 소진시까지', 'creatPnttm': '2026-12-10 10:00:00', 'bsnsSumryCn': '<p>설명</p>'},
            {'pblancNm': '서울 창업 지원', 'pblancUrl': 'https://www.bizinfo.go.kr/b', 'excInsttNm': '서울원', 'reqstBeginEndDe': '20261201 ~ 20261230'}]}}}})
        a, b = parse('bizinfo', page)
        self.assertEqual((a.due_type, a.posted, a.summary), ('quick', '2026-12-10', '설명'))
        self.assertEqual(b.due, '2026-12-30')

    def test_bizinfo_real_shapes(self):
        def one(title, tags, org='직접수행'):
            return parse('bizinfo', json.dumps({'response': {'body': {'items': {'item': {
                'pblancNm': title, 'pblancUrl': 'https://www.bizinfo.go.kr/a', 'excInsttNm': org, 'jrsdInsttNm': '경기도', 'hashtags': tags}}}}}))[0]
        every = '서울,부산,대구,인천,전남광주,대전,울산,세종,경기,강원,충북,충남,전북,경북,경남,제주'
        self.assertEqual(one('연천군 융자 지원', '금융,경기,2026').region, '경기')
        self.assertEqual(one('[호남권] 방문컨설팅', '광주,전북,전남').region, '광주, 전북, 전남')
        self.assertEqual(one('[전남] 완도군 사업', '부산').region, '')  # 제목이 지역을 적었으면 표시가 틀린 때가 있어 쓰지 않는다
        self.assertEqual(one('수출 지원', every).region, '')
        self.assertEqual([one('가', '', o).org for o in ('직접수행', '기초자치단체', '경기테크노파크')], ['경기도', '경기도', '경기테크노파크'])

    def test_msit_real_shape(self):
        i, = parse('msit', json.dumps({'response': [{'header': {'resultCode': '00'}}, {'body': {'totalCount': 4288, 'items': [{'item': {
            'pressDt': '2026-12-11', 'subject': '사업 공고', 'viewUrl': 'https://www.msit.go.kr/bbs/view.do?mId=311&nttSeqNo=1'}}]}}]}))
        self.assertEqual((i.title, i.posted, i.due_type, i.url[-10:]), ('사업 공고', '2026-12-11', 'unknown', 'nttSeqNo=1'))

    def test_msit_notice_text(self):
        files = [{'file': {'fileName': n, 'fileUrl': f'https://www.msit.go.kr/down?a=1&amp;n={n[-2:]}'}} for n in ('공고.hwpx', '공고.md')]
        i, = parse('msit', json.dumps({'response': [{}, {'body': {'items': [{'item': {
            'pressDt': '2026-12-11', 'subject': '사업 공고', 'viewUrl': 'https://www.msit.go.kr/1', 'files': files}}]}}]}))
        self.assertEqual(i.docs, ['https://www.msit.go.kr/down?a=1&n=md'])

    def test_mss(self):
        item = lambda title, start, due, n: (
            f'<item><itemId>{n}</itemId><title><![CDATA[{title}]]></title><dataContents><![CDATA[<br />붙임과 같이 게시합니다.&nbsp;]]></dataContents>'
            f'<applicationStartDate>{start}</applicationStartDate><applicationEndDate>{due}</applicationEndDate>'
            f'<viewUrl><![CDATA[https://www.mss.go.kr/View.do?cbIdx=310&bcIdx={n}]]></viewUrl></item>')
        page = ('<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>00</resultCode></header><body><items>'
                + item('2027년 공정자동화 지원사업 공고', '2026-12-11', '2027-01-21', 1) + item('수출지원사업 통합공고', '', '', 2) + '</items></body></response>')
        a, b = parse('mss', page)
        self.assertEqual((a.start, a.due, a.url, a.summary), ('2026-12-11', '2027-01-21', 'https://www.mss.go.kr/View.do?cbIdx=310&bcIdx=1', '붙임과 같이 게시합니다.'))
        self.assertEqual((b.due_type, b.due), ('unknown', None))
        self.assertEqual(parse('mss', '<response><header><resultCode>00</resultCode></header><body><items/></body></response>'), [])
        with self.assertRaises(ValueError):
            parse('mss', '<response><header><resultCode>30</resultCode><resultMsg>LIMIT</resultMsg></header></response>')

    def test_fanfan(self):
        row = {'sprtBizNm': '「2026 콘텐츠 제작 지원사업」', 'sprtBizUrl': 'https://fanfandaero.kr/a?sprtBizCd=1', 'rcritBgngYmd': '20261209', 'rcritEndYmd': '20261223',
               'progrsSttusNm': '공고중', 'sprtBizTrgtNm': '소상공인', 'sprtBizCtpvNm': '전국', 'operInstNm': '한국중소벤처기업유통원', 'sprtBizPurpose': '제작비'}
        page = json.dumps({'resultCode': '00', 'totalCount': 2, 'item': [row, {**row, 'progrsSttusNm': '작성중'}]})
        i, = parse('fanfan', page)
        self.assertEqual((i.start, i.due, i.target, i.region), ('2026-12-09', '2026-12-23', '소상공인', '전국'))

    def test_key_error_is_a_failure(self):
        for s in ('bizinfo', 'kstartup', 'msit', 'mss', 'fanfan'):
            with self.assertRaises(ValueError):
                parse(s, '<OpenAPI_ServiceResponse><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>')


class OneBadEntry(unittest.TestCase):
    def test_others_survive(self):
        page = json.dumps({'data': [{'biz_pbanc_nm': '제목만 있음'}, {'biz_pbanc_nm': '모집 공고', 'detl_pg_url': 'www.k-startup.go.kr/1'}]})
        self.assertEqual([i.title for i in parse('kstartup', page)], ['모집 공고'])
        with self.assertRaises(ValueError):
            parse('kstartup', json.dumps({'data': [{'other': 1}]}))


class Sorting(unittest.TestCase):
    def test_kind(self):
        self.assertEqual(sort_kind('gov', '2027년 투자유치 설명회 개최', 'unknown'), ('event', 'none'))
        self.assertEqual(sort_kind('gov', '지원사업 설명회 참가기업 모집', 'date'), ('event', 'date'))
        self.assertEqual(sort_kind('gov', '선정 결과 안내', 'unknown'), ('news', 'none'))
        self.assertEqual(sort_kind('gov', '전문사관 후보생 합격자 공고', 'unknown'), ('news', 'none'))
        self.assertEqual(sort_kind('gov', '수행기관 모집 공고', 'unknown'), ('gov', 'unknown'))
        self.assertEqual(sort_kind('gov', '2026 안보 전략 발표', 'unknown'), ('news', 'none'))

    def test_readable_date_is_never_dropped(self):
        self.assertEqual(sort_kind('gov', 'R&D 결과물 사업화 지원사업 참여기업 모집 공고', 'date'), ('gov', 'date'))
        self.assertEqual(sort_kind('gov', 'R&D 결과물 사업화 지원사업 참여기업 모집 공고', 'unknown'), ('gov', 'unknown'))
        self.assertEqual(sort_kind('gov', '참여기업 모집 결과 안내', 'unknown'), ('news', 'none'))
        self.assertEqual(sort_kind('gov', '데모데이 참가기업 모집 공고', 'unknown'), ('event', 'unknown'))


if __name__ == '__main__':
    unittest.main()
