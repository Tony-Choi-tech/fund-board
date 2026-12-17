"""웹 주소를 예의 있게 연다: 같은 사이트에는 한 번에 하나씩, 간격을 두고."""
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

AGENT = 'Mozilla/5.0 (compatible; personal-notice-reader)'
LIMIT = 5_000_000
GAP = defaultdict(lambda: 2, {'www.primer.kr': 5})  # robots.txt가 더 긴 간격을 요구하는 곳

_tls = ssl.create_default_context()
_tls.set_ciphers('DEFAULT@SECLEVEL=1')  # 일부 공공기관 서버가 옛 암호 방식만 받는다. 인증서 확인은 그대로 한다.
# 한국벤처투자 서버가 빠뜨리고 보내는 중간 인증서를 채운다. shortcut: 2027-11-02에 끝남, 그 전에 서버가 고쳐졌는지 보고 지우거나 바꿈
_tls.load_verify_locations(Path(__file__).with_name('thawte-tls-rsa-ca-g1.pem'))
_locks = defaultdict(threading.Lock)
_last = defaultdict(float)


def fetch_bytes(url, limit=LIMIT):
    host = urlsplit(url).netloc
    with _locks[host]:
        for wait in (15, 40):  # 끊기면 더 오래 기다리며 한 번만 다시 연다. GitHub 서버에서는 공공 API가 가끔 끊긴다
            time.sleep(max(0, _last[host] + GAP[host] - time.monotonic()))
            try:
                request = urllib.request.Request(url, headers={'User-Agent': AGENT})
                with urllib.request.urlopen(request, timeout=wait, context=_tls) as r:
                    body = r.read(limit + 1)
                break
            except urllib.error.HTTPError:  # 사이트가 대답한 거절은 다시 물어도 같다
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if wait == 40:
                    raise
            finally:
                _last[host] = time.monotonic()
    if len(body) > limit:
        raise ValueError(f'{limit // 1_000_000}MB보다 큼')
    return body


def fetch(url):
    body = fetch_bytes(url)
    for charset in ('utf-8-sig', 'cp949'):
        try:
            return body.decode(charset)
        except UnicodeDecodeError:
            pass
    return body.decode('utf-8', 'replace')


def read_text(path):
    """메모장이 어떤 방식으로 저장했든 읽는다."""
    body = path.read_bytes()
    for charset in ('utf-16',) if body[:2] in (b'\xff\xfe', b'\xfe\xff') else ('utf-8-sig', 'cp949'):
        try:
            return body.decode(charset)
        except UnicodeDecodeError:
            pass
    return body.decode('utf-8', 'replace')


def api_key(name):
    """.env에 적은 인증키. 주소에 넣을 수 있게 바꿔 돌려준다. 없으면 빈 글자."""
    key = os.environ.get(name, '').strip()  # 붙여 넣을 때 줄바꿈이 딸려 오기도 한다
    env = Path(__file__).parent.parent / '.env'
    if not key and env.exists():
        found = re.search(rf'^[ \t]*{name}[ \t]*=[ \t]*(\S.*?)[ \t\r]*$', read_text(env), re.M)
        key = found[1].strip('"\'') if found else ''
    return quote(unquote(key), safe='')
