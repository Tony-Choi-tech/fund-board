"""어디에서 무엇을 어떻게 읽는지. 출처마다 읽는 함수가 하나씩 있다.

읽는 함수는 (출처, 받은 글, 주소, 오늘)을 받아 Item 목록을 돌려준다.
화면 모양이 달라져 읽을 수 없으면 빈 목록 대신 ValueError를 낸다.
"""
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .dates import parse_due
from .match import REGIONS
from .store import Item

KST = timezone(timedelta(hours=9))
PORTAL = 'DATA_GO_KR_KEY'  # 공공데이터포털은 키 하나를 모든 API가 함께 쓴다


@dataclass
class Source:
    id: str
    name: str
    home: str
    kind: str
    urls: list
    parse: object
    needs_key: str = ''         # .env에 적은 인증키의 이름
    may_be_empty: bool = False  # 기사 목록은 모집 글이 하나도 없는 날이 있다
    private: str = ''           # 웹에 공개하지 않고 이 PC에서만 보는 이유


# ── 정리 ────────────────────────────────────────────────

_RESULT = re.compile(r'결과(?!물)|수상작|합격자|접수현황|질의응답|안내서|가이드북|사칭')
_EVENT = re.compile(r'데모데이|설명회|세미나|콘퍼런스|컨퍼런스|포럼|밋업|투어|특강|네트워킹|참관|개최')
_CALLING = re.compile(r'모집|신청|접수')
_OPEN = re.compile(r'모집|공모|지원|공고|신청|참가|접수')


def sort_kind(kind, title, due_type):
    """제목에 분명한 낱말이 있을 때만 종류를 바꾼다. 신청받는 글인데 마감일을 못 읽었으면 확인이 필요한 글로 남긴다."""
    if due_type != 'date' and _RESULT.search(title):
        return 'news', 'none'
    if _EVENT.search(title):
        kind = 'event'
    elif due_type == 'unknown' and not _OPEN.search(title):
        kind = 'news'
    calm = kind == 'news' or kind == 'event' and not _CALLING.search(title)
    return kind, 'none' if due_type == 'unknown' and calm else due_type


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ')).strip()


def _day(text):
    m = re.search(r'(20\d\d)[-./]\s*(\d{1,2})[-./]\s*(\d{1,2})', text or '')
    return m and f'{m[1]}-{int(m[2]):02}-{int(m[3]):02}'


def _item(s, title, url, due_text, today, **more):
    # 연도가 없는 마감일은 올린 날을 기준으로 해를 정한다. 오늘을 기준으로 하면 지난 공고가 내년 것이 된다.
    base = date.fromisoformat(more['posted']) if more.get('posted') else today
    due_type, start, due = parse_due(due_text, base)
    kind, due_type = sort_kind(s.kind, title, due_type)
    if due_type != 'date':
        start = due = None
    return Item(s.id, more.pop('org', s.name), title, url, kind, due_type, due=due, start=start,
                due_text=(due_text or '')[:200], **more)


# ── 게시판 ───────────────────────────────────────────────

def nipa(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('tr'):
        a = tr.select_one('a[href*="/home/2-2/"]')
        period = re.search(r'신청기간\s*:\s*([\d:~\s-]+)', _text(tr))
        if a:
            out.append(_item(s, _text(a), urljoin(url, a['href']), period and period[1].strip(), today,
                             posted=_day(_text(tr.select('td')[-1]))))
    return out


def sba(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('tr.grid_list.tbody'):
        a = tr.select_one('a.posting')
        link = re.search(r"PostingDetail\.aspx\?[^'\"]+", unescape(str(tr)))
        period = re.search(r'20\d\d-\d\d-\d\d\s*~\s*20\d\d-\d\d-\d\d', _text(tr))
        if a and link:
            out.append(_item(s, _text(a), urljoin(url, link[0]), period and period[0], today))
    if not out and '점검 중' in page:
        raise ValueError('사이트 점검 중. 끝나면 저절로 다시 모음')
    return out


def kised(s, page, url, today):
    out = []
    for li in BeautifulSoup(page, 'lxml').select('li'):
        title = li.select_one('b.ls_tit')
        if title:
            due = re.search(r'마감일자\s*:\s*[\d :-]+', _text(li))
            out.append(_item(s, _text(title), urljoin(url, li.select_one('a')['href']), due and due[0], today))
    return out


def kisa(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('tr'):
        a = tr.select_one('td.sbj a')
        if a:
            out.append(_item(s, _text(a), re.sub(r'&page=\d+', '', urljoin(url, a['href'])), _text(a), today,
                             posted=_day(_text(tr.select_one('td.date')))))
    return out


def fintech(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('tbody tr'):
        a = tr.select_one('td.title a')
        if a and not re.search(r'마감\s*\)', _text(a)):  # 일찍 끝난 공고는 제목에 (마감)을 붙인다
            number = re.search(r"'(\w+)'", a['href'])[1]
            cells = tr.select('td')
            out.append(_item(s, _text(a), f'https://fintech.or.kr/web/board/boardContentsView.do?board_id=3&contents_id={number}',
                             _text(cells[2]), today, posted=_day(_text(cells[3]))))
    return out


def iris(s, page, url, today):
    out = []
    for li in BeautifulSoup(page, 'lxml').select('li'):
        a = li.select_one('strong.title a[onclick]')
        if a and _text(a).upper() != 'TEST':  # 운영자가 시험 삼아 올린 글이 섞여 있다
            number = re.search(r"'(\d+)'", a['onclick'])[1]
            view = f'https://www.iris.go.kr/contents/retrieveBsnsAncmView.do?ancmId={number}&ancmPrg=ancmIng'
            org = ' > '.join(dict.fromkeys(_text(li.select_one('.inst_title')).split(' > ')))
            # 모두 신청받는 글이다. 제목에 모집이나 공고라는 말이 없어도 마감일을 찾아야 한다
            item = Item(s.id, org, _text(a), view, s.kind, 'unknown', posted=_day(_text(li.select_one('.ancmDe'))))
            item.docs = [view]
            out.append(item)
    return out


# 고용노동부 공지는 대부분 인사, 입찰, 행정예고와 사업을 대신 맡을 기관을 찾는 글이다. 회사가 신청하거나 들으러 갈 글만 고른다
_FOR_FIRMS = re.compile(r'(?:참여|참가)\s*기업|장려금|지원금|지원\s*사업|일\s*경험|인턴|설명회')
_NOT_FIRMS = re.compile(r'위탁|(?:운영|지원|수행)\s*기관|운영지원센터|대학|자치단체|입찰|용역|행정예고|포상|결과|공모전|선정')


def moel(s, page, url, today):
    rows = BeautifulSoup(page, 'lxml').select('a[href*="noticeView.do?bbs_seq="][title]')
    if not rows:
        raise ValueError('공지 목록을 읽지 못함. 화면이 바뀐 것으로 보임')
    out = []
    for a in rows:
        title = re.sub(r'^\[[^\]]*\]\s*', '', _text(a))  # 앞에 [공고], [기타] 같은 구분이 붙는다
        if _FOR_FIRMS.search(title) and not _NOT_FIRMS.search(title):
            kind = sort_kind(s.kind, title, 'unknown')[0]
            item = Item(s.id, s.name, title, urljoin(url, a['href']), kind, 'none' if kind == 'news' else 'unknown',
                        posted=_day(_text(a.find_parent('tr').select_one('[aria-label="등록일"]'))))
            item.docs = [item.url]
            out.append(item)
    return out


def labelled(page):
    """공고 화면이면 이름표가 붙은 칸만 한 줄씩 남긴다. 본문에는 다른 날짜가 섞여 있다. 화면이 아닌 글은 그대로 둔다."""
    if not re.match(r'\s*(?:<!--.*?-->\s*)*<(?:!doctype|html)', page, re.I | re.S):
        return page
    soup = BeautifulSoup(page, 'lxml')
    body = soup.select_one('.board_view_wrap .b_content')  # 고용노동부는 접수 기간을 본문에 적는다
    if body:
        for br in body.select('br'):
            br.replace_with('\n')
        return body.get_text()
    return '\n'.join(_text(li) for li in soup.select('li:has(> strong)'))


def kvic(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('tr'):
        a = tr.select_one('a[href*="board_view"]')
        if a:
            number = re.search(r'\d+', a['href'])[0]
            label = tr.select_one('strong')
            title = ' '.join(filter(None, [label and _text(label), _text(a)]))
            # 펀드 운용사를 뽑는 공고라 신청 대상이 아니다. 투자 흐름을 보는 소식으로만 둔다.
            out.append(Item(s.id, s.name, title, f'{s.home}?id={number}', 'news', 'none', posted=_day(_text(tr.select('td')[-1]))))
    return out


def maru(s, page, url, today):
    out = []
    for tr in BeautifulSoup(page, 'lxml').select('table.news-table tr'):
        a = tr.select_one('a[href]')
        if a:
            out.append(_item(s, _text(a), urljoin(url, a['href']), _text(a), today, posted=_day(_text(tr.select('td')[-1]))))
    return out


# ── 투자사 신청 페이지 ──────────────────────────────────────

def read_page(page):
    soup = BeautifulSoup(page, 'lxml')
    for x in soup(['script', 'style', 'noscript']):
        x.decompose()
    return _text(soup)


def _rounds(pattern, title):
    """회차를 정해 뽑는 곳. pattern은 no(회차)와 due(기간)를 찾는다."""
    def parse(s, page, url, today):
        m = re.search(pattern, read_page(page))
        if not m:
            raise ValueError('모집 기간을 찾지 못함. 화면이 바뀐 것으로 보임')
        year = m.groupdict().get('year')
        when = f"{year}.{m['due']}" if year else m['due']
        due_type, start, due = parse_due(when, today)
        if due_type != 'date':
            raise ValueError('모집 기간을 읽지 못함')
        if due[:10] < today.isoformat():
            return [Item(s.id, s.name, f'{s.name} 다음 모집 대기', url, 'invest', 'none', summary=f'지난 모집은 {due[:10]}에 마감됨')]
        no = re.sub(r'\D', '', m['no']).lstrip('0')
        label = title.format(no=no, year=year)
        return [Item(s.id, s.name, label, f'{url}#{(year or "") + no}', 'invest', 'date', due=due, start=start, due_text=when)]
    return parse


def _standing(proof, title, due_type, summary):
    """언제나 열려 있는 창구. 신청 문구가 사라지면 실패로 알린다."""
    def parse(s, page, url, today):
        if not re.search(proof, read_page(page)):
            raise ValueError('신청 문구를 찾지 못함. 화면이 바뀐 것으로 보임')
        return [Item(s.id, s.name, title, url, 'invest', due_type, summary=summary)]
    return parse


# ── 기사 제목 ─────────────────────────────────────────────

_CALL = re.compile(r'모집|참가\s*기업|참여\s*기업|지원\s*접수')


def feed(s, page, url, today):
    entries = BeautifulSoup(page, 'xml').select('item')
    if not entries:
        raise ValueError('새 글 목록을 읽지 못함')
    out = []
    for e in entries:
        title = _text(e.title)
        if _CALL.search(title) and '채용' not in title:
            posted = parsedate_to_datetime(e.pubDate.text).astimezone(KST).date().isoformat()
            out.append(Item(s.id, s.name, title, e.link.text.strip().split('?utm_')[0], 'news', 'none', posted=posted))
    return out


# ── 공공데이터포털 API ───────────────────────────────────────

def _json(page):
    try:
        return json.loads(page)
    except ValueError:
        reason = re.search(r'<(?:returnAuthMsg|errMsg|resultMsg)>([^<]+)', page)
        raise ValueError('API가 거절함: ' + (reason[1] if reason else '알 수 없는 응답')) from None


def _entries(data):
    """응답 안에서 공고 목록을 찾는다. 한 건이면 목록 대신 낱개로 오는 경우가 있다."""
    data = data.get('response', data)
    if isinstance(data, list):  # 과기정통부 응답은 [{header}, {body}] 모양으로 온다고 알려져 있음
        data = {k: v for part in data for k, v in part.items()}
    body = data.get('body', data)
    found = body.get('data', body.get('items', body.get('item'))) or []
    if isinstance(found, dict):
        found = found.get('item') or []
    found = [found] if isinstance(found, dict) else found
    return [x.get('item', x) for x in found]


def _each(page, read):
    return _read_each(_entries(_json(page)), read)


def _read_each(entries, read):
    """항목을 하나씩 읽는다. 하나가 이상하면 그것만 건너뛰고, 모두 이상하면 실패로 알린다."""
    out = []
    for x in entries:
        try:
            out.append(read(x))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    if entries and not out:
        raise ValueError('API 응답의 모양이 바뀐 것으로 보임')
    return out


def _plain(text):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]*>', ' ', unescape(text or ''))).strip()[:200]


def _link(url):
    return url if re.match(r'https?://', url or '') else 'https://' + (url or '').lstrip('/')


def _dashes(text):
    return re.sub(r'(?<!\d)(20\d\d)(\d\d)(\d\d)(?!\d)', r'\1-\2-\3', text or '')


def _may_apply(x):
    """K-Startup이 따로 주는 창업 기간과 신청 대상. match.py가 이 글자를 읽어 회사와 맞춰 본다."""
    years, who = x.get('biz_enyy') or '', [w for w in (x.get('aply_trgt') or '').split(',') if w]
    limit = max(map(int, re.findall(r'(\d+)년미만', years)), default=0)
    firms = sum('기업' in w for w in who)
    return ' / '.join(filter(None, [
        f'업력 {limit}년 미만' if limit else '예비 창업자만' if years else '',
        '' if 0 < firms < len(who) or not who else '기업만' if firms else '개인, 학교만', _plain(x.get('aply_trgt_ctnt'))]))


def kstartup(s, page, url, today):
    return _each(page, lambda x: _item(s, _plain(x['biz_pbanc_nm']), _link(x['detl_pg_url']),
                  _dashes(f"{x.get('pbanc_rcpt_bgng_dt') or ''} ~ {x.get('pbanc_rcpt_end_dt') or ''}"), today,
                  org=x.get('pbanc_ntrp_nm') or s.name, region=x.get('supt_regin') or '',
                  target=_may_apply(x), summary=_plain(x.get('pbanc_ctnt'))))


def _where(title, tags):
    """기업마당은 신청할 수 있는 지역을 해시태그로 준다. 거의 모두 적혀 있으면 전국이다."""
    if re.search('|'.join(REGIONS.values()), ' '.join(re.findall(r'^\[([^\]]*)\]', title))):
        return ''
    found = [t for t in (tags or '').split(',') if t in REGIONS or t == '전남광주']
    return ', '.join(found) if len(found) < 15 else ''


def bizinfo(s, page, url, today):
    # 담당 기관 칸에 이름 대신 '직접수행'이나 '기초자치단체'라고만 적힌 글이 많다
    org = lambda x: next((x[k] for k in ('excInsttNm', 'jrsdInsttNm') if x.get(k) and x[k] not in ('직접수행', '기초자치단체')), s.name)
    def one(x):
        item = _item(s, _plain(x['pblancNm']), _link(x['pblancUrl']), _dashes(x.get('reqstBeginEndDe')), today,
                     org=org(x), region=_where(_plain(x['pblancNm']), x.get('hashtags')), posted=_day(_dashes(x.get('creatPnttm'))),
                     target=_plain(x.get('trgetNm')), summary=_plain(x.get('bsnsSumryCn')))
        item.paper = [_link(unescape(u)) for u in (x.get('printFlpthNm') or '').split('@') if u]
        return item
    return _each(page, one)


def msit(s, page, url, today):
    def one(x):
        item = _item(s, _plain(x['subject']), _link(unescape(x['viewUrl'])), _plain(x['subject']), today, posted=_day(x.get('pressDt')))
        files = [f['file'] for f in x.get('files') or []]
        item.docs = [_link(unescape(f['fileUrl'])) for f in files if f['fileName'].endswith('.md')]
        return item
    return _each(page, one)


def mss(s, page, url, today):
    doc = BeautifulSoup(page, 'xml')
    text = lambda x, name: x.find(name).text.strip() if x.find(name) else ''
    if text(doc, 'resultCode') != '00':
        raise ValueError('API가 거절함: ' + (text(doc, 'returnAuthMsg') or text(doc, 'resultMsg') or '알 수 없는 응답'))
    return _read_each(doc.find_all('item'), lambda x: _item(
        s, _plain(text(x, 'title')), _link(text(x, 'viewUrl')),
        f"{text(x, 'applicationStartDate')} ~ {text(x, 'applicationEndDate')}", today, summary=_plain(text(x, 'dataContents'))))


def fanfan(s, page, url, today):
    ready = [x for x in _entries(_json(page)) if x.get('progrsSttusNm') != '작성중']  # 아직 공고하지 않은 글
    return _read_each(ready, lambda x: _item(s, _plain(x['sprtBizNm']), _link(x['sprtBizUrl']),
                      _dashes(f"{x.get('rcritBgngYmd') or ''} ~ {x.get('rcritEndYmd') or ''}"), today, org=x.get('operInstNm') or s.name,
                      region=x.get('sprtBizCtpvNm') or '', target=_plain(x.get('sprtBizTrgtNm')), summary=_plain(x.get('sprtBizPurpose'))))


# ── 출처 목록 ─────────────────────────────────────────────

_API = 'https://apis.data.go.kr'


def _pages(count, template):
    return [template.replace('{page}', str(n)) for n in range(1, count + 1)]


NEWS = '기사는 그 사이트에서 봄'
SOURCES = [
    Source('kstartup', 'K-Startup', 'https://www.k-startup.go.kr', 'gov', _pages(
        5, _API + '/B552735/kisedKstartupService02/getAnnouncementInformation02?serviceKey={key}&page={page}&perPage=100'
                  '&returnType=json&cond%5Brcrt_prgs_yn%3A%3AEQ%5D=Y'), kstartup, needs_key=PORTAL),
    Source('bizinfo', '기업마당', 'https://www.bizinfo.go.kr', 'gov', _pages(
        15, _API + '/1421000/bizinfo/pblancBsnsService?serviceKey={key}&pageNo={page}&numOfRows=100&dataType=json'), bizinfo, needs_key=PORTAL),
    # numOfRows를 늘려도 한 번에 10건씩만 준다. 50건이면 석 달 치다. 마감일은 첨부한 공고문에서 읽는다
    Source('msit', '과학기술정보통신부', 'https://www.msit.go.kr', 'gov', _pages(
        5, _API + '/1721000/msitannouncementinfo/businessAnnouncMentList?ServiceKey={key}&pageNo={page}&numOfRows=10&returnType=json'),
        msit, needs_key=PORTAL),
    # 아래 두 곳은 하루 100번까지만 부를 수 있다
    Source('mss', '중소벤처기업부', 'https://www.mss.go.kr', 'gov',
           [_API + '/1421000/mssBizService_v2/getbizList_v2?serviceKey={key}&pageNo=1&numOfRows=100&startDate={from}&endDate={to}'], mss, needs_key=PORTAL),
    Source('fanfan', '중소벤처기업유통원', 'https://fanfandaero.kr', 'gov', [
        _API + f'/B555280/sprtBizInfos1/getSprtBizInfos1?serviceKey={{key}}&pageNo=1&numOfRows=500&sprtBizYr={y}' for y in ('{year}', '{next}')],
        fanfan, needs_key=PORTAL),

    Source('nipa', '정보통신산업진흥원', 'https://www.nipa.kr/home/2-2', 'gov', _pages(3, 'https://www.nipa.kr/home/2-2?curPage={page}'), nipa),  # 웹에도 싣는다: 초대받은 사내 사람만 보고 제목, 날짜, 링크뿐이다 (Tony, 2026-12-14)
    Source('sba', '서울경제진흥원', 'https://www.sba.seoul.kr/Pages/BusinessApply/Posting.aspx', 'gov',
           ['https://www.sba.seoul.kr/Pages/BusinessApply/Posting.aspx'], sba),
    Source('kised', '창업진흥원', 'https://www.kised.or.kr/misAnnouncement/index.es?mid=a10302000000', 'gov',
           ['https://www.kised.or.kr/misAnnouncement/index.es?mid=a10302000000'], kised),
    # 정부 R&D 통합 공고. 목록에는 마감일이 없어 공고 화면에서 읽는다
    Source('iris', 'IRIS(정부 R&D)', 'https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituListView.do', 'gov', [
        f'https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituListView.do?ancmPrg={state}&pageIndex={page}'
        for state in ('ancmIng', 'ancmPre') for page in (1, 2, 3)], iris),
    # 하루에 서너 건씩 올라와 다섯 쪽이면 한 달 치다. 회사가 볼 글이 하나도 없는 달이 있다. 제목, 날짜, 링크만 쓴다
    Source('moel', '고용노동부', 'https://www.moel.go.kr/news/notice/noticeList.do', 'gov',
           _pages(5, 'https://www.moel.go.kr/news/notice/noticeList.do?pageIndex={page}'), moel, may_be_empty=True),
    Source('kisa', '한국인터넷진흥원', 'https://www.kisa.or.kr/401', 'gov', _pages(2, 'https://www.kisa.or.kr/401?page={page}'), kisa),
    # 목록 화면은 빈 틀만 주고 글은 아래 주소에서 따로 가져온다
    Source('fintech', '한국핀테크지원센터', 'https://fintech.or.kr/web/board/boardContentsListPage.do?board_id=3', 'gov',
           ['https://fintech.or.kr/web/board/boardContentsList.do?board_id=3'], fintech),
    Source('kvic', '한국벤처투자', 'https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice', 'news',
           ['https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice'], kvic),
    Source('maru', 'MARU', 'https://asan-nanum.org/news/notice/', 'invest', ['https://asan-nanum.org/news/notice/'], maru),

    Source('sparkclaw', '스파크클로', 'https://www.sparkclaw.co.kr/', 'invest', ['https://www.sparkclaw.co.kr/'],
           _rounds(r'Cohort (?P<no>\d+) · (?P<due>.{5,30}? 마감)', '스파크클로 {no}기 모집')),
    Source('primer', '프라이머', 'https://www.primer.kr/apply', 'invest', ['https://www.primer.kr/apply'],
           _rounds(r'배치 (?P<no>\d+)기.*?Application Period (?P<due>20.{5,40}?~.{5,20}?시)', '프라이머 배치 {no}기 모집')),
    Source('kiaac', '바른동행', 'https://apply.koreainvestment.ac/', 'invest', ['https://apply.koreainvestment.ac/'],
           _rounds(r'바른동행 (?P<year>20\d\d) (?P<no>\d+차) 모집 (?P<due>[\d.]+\s*~\s*[\d.]+)', '바른동행 {year} {no}차 모집')),
    Source('sparklabs', '스파크랩', 'https://sparklabs.co.kr/kr/program', 'invest', ['https://sparklabs.co.kr/kr/program'],
           _standing('모집 소식 받기', '스파크랩 배치 모집 일정 대기', 'none', '모집 일정은 메일 알림으로 알려 줌. 페이지에서 알림을 신청할 수 있음')),
    Source('mashup', '매쉬업벤처스', 'https://www.mashupventures.co/apply/', 'invest', ['https://www.mashupventures.co/apply/'],
           _standing('투자 검토 신청하기', '매쉬업벤처스 투자 검토 신청', 'always', '초기 단계 위주. 최대 5억 원까지 투자한다고 안내함')),
    Source('futureplay', '퓨처플레이', 'https://futureplay.co/contact', 'invest', ['https://futureplay.co/contact'],
           _standing('Submit application', '퓨처플레이 투자 제안 보내기', 'always', '신청 양식과 파일 첨부')),
    Source('kakao', '카카오벤처스', 'https://www.kakao.vc/contact', 'invest', ['https://www.kakao.vc/contact'],
           _standing('사업계획서를 제출할 수 있', '카카오벤처스 사업계획서 제출', 'always', '페이지에서 사업계획서를 제출함')),
    Source('antler', '앤틀러코리아', 'https://asia.antler.co/korea', 'invest', ['https://asia.antler.co/korea'],
           _standing('Fast-Track', '앤틀러코리아 창업 프로그램 신청', 'always', '매출이 있는 팀은 빠른 심사로 신청할 수 있음')),

    Source('wowtale', '와우테일', 'https://wowtale.net', 'news', ['https://wowtale.net/feed/'], feed, may_be_empty=True, private=NEWS),
    Source('platum', '플래텀', 'https://platum.kr', 'news', ['https://platum.kr/feed'], feed, may_be_empty=True, private=NEWS),
    Source('venturesquare', '벤처스퀘어', 'https://www.venturesquare.net', 'news', ['https://www.venturesquare.net/feed'], feed, may_be_empty=True, private=NEWS),
    Source('startuprecipe', '스타트업레시피', 'https://startuprecipe.co.kr', 'news', ['https://startuprecipe.co.kr/feed'], feed, may_be_empty=True, private=NEWS),
]

# 프로그램이 읽을 수 없거나 약관이 막는 곳. 사람이 원문을 보고 적었다.
CHECKED_ON = '2026-12-10'
BY_HAND = [
    Item('hand', '디캠프', '디캠프 배치 10기 모집', 'https://dcamp.kr/program/batch', 'invest', 'date', due='2027-01-05T23:59',
         target='투자 전 기업가치 300억 원 미만', summary=f'최대 20억 원 투자 검토. {CHECKED_ON}에 사람이 확인함'),
    Item('hand', '블루포인트', '블루포인트 수시 접수', 'https://bluepoint.ac/contact/apply', 'invest', 'always',
         summary=f'온라인 접수가 점검 중이라 메일로 받음. {CHECKED_ON}에 사람이 확인함'),
]

# 수집하지 않고 바로가기만 두는 곳: (이름, 주소, 이유)
LINKS = [
    ('TIPS', 'https://www.jointips.or.kr', '약관이 복사를 막음'),
    ('디캠프', 'https://dcamp.kr', '약관이 복사를 막음'),
    ('중소기업 기술개발(SMTECH)', 'https://www.smtech.go.kr/front/ifg/no/notice02_list.do', '약관이 복사를 막음. 공고 상당수는 기업마당으로 들어옴'),
    ('정보통신기획평가원(IITP)', 'https://www.iitp.kr', '수집을 막아 둠. R&D 공고는 IRIS로 들어옴'),
    ('신용보증기금', 'https://www.kodit.or.kr', '수집을 막아 둠. 일부 공고는 기업마당으로 들어옴'),
    ('창조경제혁신센터', 'https://ccei.creativekorea.or.kr', '수집을 막아 둠. 공고 상당수는 기업마당과 K-Startup으로 들어옴'),
    ('서울테크노파크', 'https://www.seoultp.or.kr', '수집을 막아 둠. 일부 공고는 기업마당으로 들어옴'),
    ('블루포인트', 'https://bluepoint.ac/contact/apply', '화면을 프로그램이 읽지 못함'),
]
