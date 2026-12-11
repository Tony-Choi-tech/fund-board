"""공고 글에서 마감일을 읽는다. 확실하지 않으면 추측하지 않고 unknown."""
import re
from datetime import datetime, timedelta

# 연도는 네 자리, 또는 20~39 사이의 두 자리('27)만 연도로 본다.
_DATE = (r"(?:(20\d\d|'?[23]\d)\s*[-./년]\s*)?(\d{1,2})\s*[-./월]\s*(\d{1,2})(?!\d|\s*(?:억|만|천|%|년|배|명|개))\s*일?\s*\.?\s*"
         r"(?:\(\s*([월화수목금토일])(?:요일)?\s*\))?\s*,?\s*"
         r"(?:(오전|오후)?\s*(\d{1,2})(?::(\d\d)(?::\d\d)?|\s*시(?:\s*(\d{1,2})\s*분)?))?")
_RANGE = re.compile(rf'(?:{_DATE})?\s*[~∼〜～]\s*{_DATE}')
_UNTIL = re.compile(rf'{_DATE}\s*(?:까지|마감)')
_DAY = re.compile(_DATE)
_LABEL = re.compile(rf'(?:마감일?자?|마감일시|접수\s*마감)\s*[:：]\s*{_DATE}')
# 공고문에서 접수 기간을 적은 줄. 마감 전날을 기준일로 적은 줄은 마감이 아니다
_PERIOD = re.compile(r'(?:접수|신청|공모|모집|제출)\s*(?:마감|기간|기한)(?![^\n\d]{0,20}(?:전일|이후|이전))'
                     r"[^\n\d']{0,25}(?='?\d{1,4}\s*[-./년월]\s*\d{1,2}\s*[-./월일(])[^\n]{0,160}")
_QUICK = re.compile(r'소진|선착순|(?:모집|마감|접수)\s*(?:완료|마감)\s*시')
_ALWAYS = re.compile(r'상시|수시|연중')


def _moment(g, today, after=None, before=None):
    """찾은 조각 -> (datetime, 시각이 있었나). 없는 날짜거나 요일이 맞지 않으면 ValueError.

    연도가 없으면 시작일 뒤, 마감일 앞, 또는 오늘에서 60일 전보다 뒤인 가장 가까운 해로 본다.
    """
    y, m, d, weekday, half, hh, mm1, mm2 = g
    h, mi = int(hh or 0), int(mm1 or mm2 or 0)
    if half == '오후' and h < 12:
        h += 12
    if half == '오전' and h == 12:
        h = 0
    if h == 24 and mi == 0:
        h, mi = 23, 59
    if y:
        year = int(y.lstrip("'"))
        return datetime(year + 2000 if year < 100 else year, int(m), int(d), h, mi), hh is not None
    near = (after or before or today).year
    years = []
    for year in (near - 1, near, near + 1):
        try:
            years.append(datetime(year, int(m), int(d), h, mi))
        except ValueError:  # 2월 29일처럼 그해에만 없는 날
            pass
    if before:
        fit = [t for t in years if t.date() <= before][-1:]
    else:
        fit = [t for t in years if t.date() >= (after or today - timedelta(days=60))][:1]
    if not fit or weekday and '월화수목금토일'[fit[0].weekday()] != weekday:
        raise ValueError('해를 정할 수 없음')
    return fit[0], hh is not None


def _iso(x):
    return x and x[0].strftime('%Y-%m-%dT%H:%M' if x[1] else '%Y-%m-%d')


def parse_due(text, today):
    """(방식, 시작, 마감). 방식은 date, quick, always, unknown 중 하나."""
    text = re.sub(r'\s+', ' ', text or '')
    try:
        found = []
        for m in _RANGE.finditer(text):
            a, b, rest = m.groups()[:8], m.groups()[8:], text[m.end():]
            if re.search('→|➔|⇒|->|연장|변경', rest) and _DAY.search(rest):
                return 'unknown', None, None  # 바뀐 날짜가 뒤에 또 있어 어느 쪽인지 정할 수 없다
            start = _moment(a, today) if a[0] else None
            due = _moment(b, today, after=start and start[0].date())
            if a[1] and not start:
                start = _moment(a, today, before=due[0].date())
            found.append((_iso(start), _iso(due)))
        if not found:
            found = [(None, _iso(_moment(m.groups(), today))) for p in (_LABEL, _UNTIL) for m in p.finditer(text)]
    except ValueError:
        return 'unknown', None, None
    if len({due for _, due in found}) == 1:
        return ('date', *found[0])
    if not found and _QUICK.search(text):
        return 'quick', None, None
    if not found and _ALWAYS.search(text):
        return 'always', None, None
    return 'unknown', None, None


def due_in(texts, today):
    """공고문 여러 개에서 접수 기간 줄을 찾아 (방식, 시작, 마감, 찾은 줄). 줄마다 마감이 다르면 정하지 않고 unknown."""
    lines = [m[0] for t in texts for m in _PERIOD.finditer(re.sub(r'[*_]', '', t).translate({0x2018: "'", 0x2019: "'"}))]
    found = [parse_due(line, today) for line in lines]
    if found and all(f[0] == 'date' for f in found) and len({f[2] for f in found}) == 1:
        return (*found[0], re.sub(r'\s+', ' ', lines[0]).strip())
    return 'unknown', None, None, ''


def title_key(title):
    """같은 공고인지 견줄 때 쓰는 제목. 연도, 회차, 지역은 남긴다."""
    return re.sub(r'공고문?|모집|안내|[\W_]+', '', title).lower()
