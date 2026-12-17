import re
import unittest
from pathlib import Path
from datetime import date

from app.match import check_company, fold_reason, found_words

T = date(2026, 12, 11)
SOFT = check_company({'name': '소프트 회사', 'region': '서울', 'founded': '2025-05-20', 'trades': ['AI·소프트웨어'], 'words': 'AI, 바우처'})
BEAUTY = check_company({'name': '화장품 회사', 'region': '부산', 'founded': '2016-01-01', 'trades': ['화장품·패션'],
                        'avoid': '메타버스', 'also': ['운영기관 모집']})
EMPTY = check_company({'name': '이름만 적은 회사'})


def fold(title, company=SOFT, source='kisa', region='', **more):
    return fold_reason({'title': title, 'region': region, 'source': source, **more}, company, T)


class Fold(unittest.TestCase):
    def same(self, company, pairs):
        for title, want in pairs.items():
            self.assertEqual(fold(title, company), want, title)

    def test_never_for_a_company(self):
        self.same(SOFT, {
            '2027년 상상비즈아카데미 5기 운영 파트너 모집': '운영기관 모집', '신산업 분야 예비위원단 공개모집': '개인 대상',
            '2026년 청소년 기후행동 AI 활용 숏폼 공모전': '개인 대상', '제5기 신규멘토 모집': '개인 대상',
            'Announcement for the “Startup Korea Special Visa”': '비자, 귀화', '우수인재 특별귀화 추천 신청 모집 공고': '비자, 귀화',
            '2026년 중앙부처 창업지원사업 통합공고': '여러 사업 안내', '하반기 직원 채용 공고': '채용', '홍보 용역 입찰 공고': '입찰',
            'AI 기술개발 과제 주관기관 모집': '', '데이터 공급 지원사업 수행기관 모집 공고': '', '스타트업 전문 멘토링 참여기업 모집': '',
            '청년 채용 지원사업 참여기업 모집': '', '해외 입찰 지원사업 참가기업 모집': '', '2026년 SW개발자 채용기업 모집 공고': ''})
        self.assertEqual(fold('창업중심대학 신규 주관기관 모집공고', source='kised'), '운영기관 모집')

    def test_trade_depends_on_company(self):
        title = '2027 볼로냐 코스모프로프 전시회 참가기업 모집'
        self.assertEqual((fold(title), fold(title, BEAUTY), fold(title, EMPTY)), ('다른 업종', '', ''))
        self.same(SOFT, {'전통시장 활성화 지원사업 공고': '다른 업종', '중소기업·소상공인 AI 바우처 지원사업': '', '중소기업·소상공인 수출 지원사업': '',
                         '화장품 제조 AI 솔루션 공급기업 모집': '', '2027년 시험 지원사업 공고': '', '농식품 바우처 참여기업 모집': ''})
        self.assertEqual(fold('AI 스타트업 모집', BEAUTY), '')  # AI 공고는 다른 업종도 신청할 때가 많아 접지 않는다

    def test_fields_from_kstartup_come_first(self):
        old = check_company({'name': '오래된 회사', 'founded': '2010-01-01'})
        for title, target, company, want in (
                ('입주기업 모집', '업력 7년 미만 / 설명', SOFT, ''), ('입주기업 모집', '업력 7년 미만 / 설명', old, '업력 7년 이내 대상'),
                ('입주기업 모집', '업력 10년 미만 / 설명', old, ''),  # 모든 칸을 고른 공고라 제한이 없다는 뜻일 수 있다
                ('장려금 참여기업 모집', '업력 10년 미만 / 기업만 / 업력 1년 미만은 심사 제외', SOFT, ''),
                ('기업 및 예비창업자 멘토링', '업력 10년 미만 / 설명', SOFT, ''), ('상담 참가자 모집', '예비 창업자만 / 설명', SOFT, '예비 창업자 대상'),
                ('입주생 모집', '업력 10년 미만 / 개인, 학교만 / 설명', SOFT, '개인 대상'), ('중소기업 AI 교육생 모집', '업력 10년 미만 / 기업만 / 설명', SOFT, ''),
                ('중소기업 AI 교육생 모집', '업력 10년 미만 / 설명', SOFT, '개인 대상'), ('AI 융합가 양성과정 훈련생 모집', '', SOFT, '개인 대상')):
            self.assertEqual(fold(title, company, target=target), want, (title, target))

    def test_fields_from_bizinfo(self):
        shop = check_company({'name': '가게', 'trades': ['소상공인·전통시장'], 'also': ['사회적기업, 장애인기업 등']})
        for title, target, want, for_shop in (
                ('경영안정 바우처 지원사업', '소상공인', '소상공인 대상', ''), ('장애인 창업 컨설팅지원', '장애인기업', '사회적기업, 장애인기업 등', ''),
                ('사회연대경제 일경험 참여기업 모집', '사회적기업', '사회적기업, 장애인기업 등', ''),
                ('장애인고용개선장려금 사업', '장애인기업', '', ''),  # 장애인을 뽑는 회사면 신청할 수 있다
                ('수출 바우처 지원사업', '중소기업', '', '')):
            self.assertEqual((fold(title, target=target), fold(title, shop, target=target)), (want, for_shop), title)
        self.assertEqual(fold('경영안정 바우처', EMPTY, target='소상공인'), '')

    def test_region_depends_on_company(self):
        self.assertEqual((fold('[경남] 원스톱 지원센터'), fold('[경남] 원스톱 지원센터', EMPTY)), ('경남 지역 공고', ''))
        self.assertEqual((fold('청년 창업', region='부산'), fold('창업', BEAUTY, region='부산')), ('부산 지역 공고', ''))
        self.assertEqual((fold('창업', source='sba'), fold('창업', BEAUTY, source='sba')), ('', '서울 지역 공고'))
        self.assertEqual(fold('창업', region='전국'), '')
        self.same(SOFT, {'[서울ㆍ경기] 창업 지원': '', '대구 전시회 참가기업 모집': ''})

    def test_age(self):
        self.assertEqual((fold('업력 7년 이내 창업기업 모집'), fold('업력 7년 이내 창업기업 모집', BEAUTY)), ('', '업력 7년 이내 대상'))
        self.assertEqual(fold('도약 지원', BEAUTY, target='창업 후 3년 미만 또는 신산업 7년 이내'), '업력 7년 이내 대상')
        self.assertEqual((fold('예비창업패키지 모집'), fold('예비·초기 창업기업 모집'), fold('예비창업패키지 모집', EMPTY)), ('예비 창업자 대상', '', ''))

    def test_own_settings(self):
        self.assertEqual(fold('메타버스 기업 모집', BEAUTY), '빼는 낱말: 메타버스')
        only = {**BEAUTY, 'avoid': '소상공인, 특강'}
        self.assertEqual(fold('중소벤처기업부 소상공인 자금', only), '빼는 낱말: 소상공인')
        self.assertEqual(fold('중소기업ㆍ소상공인 자금', only), '')
        self.assertEqual(fold('기업 모집', only, summary='특강도 있음'), '')  # 제목만 본다
        self.assertEqual(fold('운영기관 모집 공고', BEAUTY), '')


class Hire(unittest.TestCase):
    def test_what_counts_as_hiring_support(self):
        code = (Path(__file__).parent.parent / 'web' / 'app.js').read_text('utf-8')
        hire = re.compile(re.search(r'const HIRE = /(.+)/;', code)[1])
        for title in ('청년일자리도약장려금 참여기업 모집', '미래내일 일경험 참여기업', '중소기업 연구인력지원사업 공고', '현장실습 훈련(시니어인턴십)',
                      '워라밸 포인트제 참여기업', 'K-뉴딜아카데미 사업 참여기업 모집', '중장년 경력 인재 지원(채용형)'):
            self.assertTrue(hire.search(title), title)
        for title in ('이공계 연구생활장려금 지원', '중장년 최초 창업 지원', '해양플랜트 인력양성 사업', '한미 이공분야 학생 인력교류', '초기창업패키지 모집'):
            self.assertFalse(hire.search(title), title)


class Words(unittest.TestCase):
    def test_found(self):
        f = lambda t: found_words({'title': t}, SOFT)
        self.assertEqual(f('중소기업 AI바우처 모집'), ['AI', '바우처'])
        self.assertEqual(f('Daily MAIN 소식'), [])


class Check(unittest.TestCase):
    def test_bad_values(self):
        for bad in (None, {}, {'name': '  '}, {'name': 'x' * 41}, {'name': 'a', 'region': '화성'}, {'name': 'a', 'founded': '어제'},
                    {'name': 'a', 'trades': ['없는 업종']}, {'name': 'a', 'also': '채용'}, {'name': 'a', 'words': 3}, {'name': 'a', 'x': 1}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                check_company(bad)

    def test_words_are_cleaned(self):
        self.assertEqual(check_company({'name': ' 가 ', 'words': 'AI, 바우처\n AI ,,'})['words'], 'AI, 바우처')


if __name__ == '__main__':
    unittest.main()
