"""공고가 어느 회사에 맞는지 가린다. 분명히 아닌 것만 접고, 애매하면 보여 준다."""
import re
from datetime import date

REGIONS = {'서울': '서울', '강원': '강원', '경기': '경기', '경남': '경남|경상남도', '경북': '경북|경상북도', '광주': '광주', '대구': '대구',
           '대전': '대전', '부산': '부산', '세종': '세종', '울산': '울산', '인천': '인천', '전남': '전남|전라남도',
           '전북': '전북|전라북도', '제주': '제주', '충남': '충남|충청남도', '충북': '충북|충청북도'}
AI = 'AI·소프트웨어'
TRADES = {
    AI: r'(?<![A-Za-z])(?:AI|AX|DX|SW|IT|ICT)(?![A-Za-z])|인공지능|소프트웨어|데이터|클라우드|디지털|정보보호|보안|사이버',
    '제조·소재': r'제조|소부장|뿌리산업|스마트공장|반도체',
    '바이오·의료': r'바이오|의료|헬스케어|제약|의약',
    '화장품·패션': r'화장품|코스모프로프|뷰티|패션|의류',
    '농수산·식품': r'농업|농산업|농식품|농촌|어업|수산|축산|임업|식품',
    '콘텐츠·관광': r'콘텐츠|게임|웹툰|영화|관광',
    '환경·에너지': r'환경산업|탄소|에너지|기후테크',
    '소상공인·전통시장': r'소상공인|전통시장',
}
_SOCIAL = '사회적기업, 장애인기업 등'
ALSO = ('운영기관 모집', '입찰', '개인 대상', '비자, 귀화', _SOCIAL)  # 보통은 접지만 회사가 원하면 보여 주는 것
_PERSON = re.compile(r'위원단|평가위원|심사위원|멘토\s*모집|청소년|대학생|서포터즈|기자단|수강생|교육생|훈련생')
_VISA = re.compile(r'비자|귀화|\bvisa\b|naturalization', re.I)
_STATED = re.compile(r'(?:업력 (?P<limit>\d+)년 미만|(?P<future>예비 창업자만))?(?: / )?(?P<who>기업만|개인, 학교만)?(?: / |$)')  # sources.py의 _may_apply가 적은 것
_AGE = re.compile(r'(\d{1,2})\s*년\s*(?:이내|미만|이하)')


def check_company(data):
    """화면에서 보낸 회사 정보를 확인해 정리한다. 올바르지 않으면 ValueError."""
    if not isinstance(data, dict) or set(data) - {'name', 'region', 'founded', 'trades', 'words', 'avoid', 'also'}:
        raise ValueError('회사 정보가 올바르지 않음')
    text = {k: data.get(k, '') for k in ('name', 'region', 'founded', 'words', 'avoid')}
    if not all(isinstance(v, str) and len(v) <= 500 for v in text.values()):
        raise ValueError('글자가 너무 김')
    name = text['name'].strip()
    if not 1 <= len(name) <= 40:
        raise ValueError('회사 이름을 40자 안으로 적어야 함')
    if text['region'] not in ('', *REGIONS):
        raise ValueError('모르는 지역')
    if text['founded']:
        date.fromisoformat(text['founded'])
    for key, known in (('trades', TRADES), ('also', ALSO)):
        if not isinstance(data.get(key, []), list) or any(x not in known for x in data.get(key, [])):
            raise ValueError('모르는 항목')
    return {**text, 'name': name, 'words': ', '.join(_split(text['words'])), 'avoid': ', '.join(_split(text['avoid'])),
            'trades': data.get('trades', []), 'also': data.get('also', [])}


def _split(words):
    return list(dict.fromkeys(filter(None, (w.strip() for w in re.split(r'[,\n]', words)))))


def _hits(words, item):
    text = ' '.join(item.get(k) or '' for k in ('title', 'target', 'summary'))
    # 영어 낱말은 다른 낱말의 일부가 아닐 때만 센다. Daily 안의 AI는 아니다
    return [w for w in _split(words) if re.search(
        rf'(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])' if w.isascii() else re.escape(w), text, re.I)]


def found_words(item, company):
    return _hits(company['words'], item)


def _avoided(words, title):
    """제목에 있는 빼는 낱말. 소상공인과 중소기업을 함께 받는 사업은 '소상공인'으로 빼지 않는다."""
    both = re.search(r'중소기업|스타트업|벤처', title.replace('중소벤처기업부', ''))
    return [w for w in _hits(words, {'title': title}) if not (w == '소상공인' and both)]


def _never(item):
    title = item['title']
    if not re.search(r'지원사업|(?:참여|참가|채용)\s*기업', title):
        if '채용' in title:
            return '채용'
        if re.search(r'입찰|용역', title):
            return '입찰'
    # 창업진흥원의 주관기관은 사업을 대신 운영할 대학이나 기관이다. 다른 곳에서는 과제를 맡을 회사일 수 있어 둔다
    if re.search(r'운영\s*(?:기관|파트너|사)\s*모집', title) or '주관기관' in title and item.get('source') in ('kised', 'kstartup'):
        return '운영기관 모집'
    who = _STATED.match(item.get('target') or '')
    who = who and who['who']
    if who == '개인, 학교만' or who != '기업만' and _PERSON.search(title):
        return '개인 대상'
    if item.get('target') in ('사회적기업', '마을기업', '장애인기업', '여성기업') and re.search(
            r'사회적|사회연대|마을기업|장애인\s*(?:기업|창업)|여성.{0,4}기업', title):
        return _SOCIAL
    if _VISA.search(title):
        return '비자, 귀화'
    return '여러 사업 안내' if '통합공고' in title else ''


def fold_reason(item, company, today):
    """이 회사에게 접어 둘 이유. 애매하면 빈 글자를 돌려주어 그대로 보여 준다."""
    title = item['title']
    reason = _never(item)
    if reason and reason not in company['also']:
        return reason
    avoid = _avoided(company['avoid'], title)
    if avoid:
        return f'빼는 낱말: {avoid[0]}'

    where = ' '.join([item['region'] or '', *re.findall(r'^\s*\[([^\]]*)\]', title), '서울' if item.get('source') == 'sba' else ''])
    regions = [name for name, pattern in REGIONS.items() if re.search(pattern, where)]
    if company['region'] and regions and company['region'] not in regions and '전국' not in where:
        return f'{regions[0]} 지역 공고'

    if company['founded']:
        target = item.get('target') or ''
        stated = _STATED.match(target)
        limit = stated and stated['limit']
        if stated and stated['future']:
            return '예비 창업자 대상'
        # 정해진 항목이 있으면 설명 글은 보지 않는다. 10년은 모든 칸을 고른 것이라 제한이 없다는 뜻일 수 있다
        years = [int(n) for n in _AGE.findall(title if limit else f'{title} {target}')] + ([int(limit)] if limit else [])
        born = date.fromisoformat(company['founded'])
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        if years and age >= max(years) and limit != '10':
            return f'업력 {max(years)}년 이내 대상'
        if not limit and re.search(r'예비\s*창업', title) and not re.search(r'초기|도약|기창업|창업\s*기업', title):
            return '예비 창업자 대상'

    if item.get('target') == '소상공인' and company['trades'] and '소상공인·전통시장' not in company['trades']:
        return '소상공인 대상'
    trades = {name for name, pattern in TRADES.items() if re.search(pattern, title)}
    if re.search(r'중소기업|벤처|스타트업|창업', title):
        trades.discard('소상공인·전통시장')
    # AI 공고는 다른 업종의 회사도 신청할 때가 많아 업종이 달라도 접지 않는다
    if company['trades'] and trades and AI not in trades and not trades & set(company['trades']) and not found_words(item, company):
        return '다른 업종'
    return ''
