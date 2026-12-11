"""시험용: 공고 사이트마다 한 번씩만 열어 보고 결과를 적는다. 인증키는 쓰지 않는다."""
import os
import re
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

AGENT = 'Mozilla/5.0 (compatible; personal-notice-reader)'
API = 'https://apis.data.go.kr'  # 키 없이 부르면 거절하는 대답이 온다. 대답이 오면 접속은 되는 것이다
SITES = {
    'K-Startup API': API + '/B552735/kisedKstartupService02/getAnnouncementInformation02',
    '기업마당 API': API + '/1421000/bizinfo/pblancBsnsService',
    '과학기술정보통신부 API': API + '/1721000/msitannouncementinfo/businessAnnouncMentList',
    '중소벤처기업부 API': API + '/1421000/mssBizService_v2/getbizList_v2',
    '중소벤처기업유통원 API': API + '/B555280/sprtBizInfos1/getSprtBizInfos1',
    '정보통신산업진흥원': 'https://www.nipa.kr/home/2-2?curPage=1',
    '서울경제진흥원': 'https://www.sba.seoul.kr/Pages/BusinessApply/Posting.aspx',
    '창업진흥원': 'https://www.kised.or.kr/misAnnouncement/index.es?mid=a10302000000',
    'IRIS': 'https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituListView.do?ancmPrg=ancmIng&pageIndex=1',
    '한국인터넷진흥원': 'https://www.kisa.or.kr/401?page=1',
    '한국핀테크지원센터': 'https://fintech.or.kr/web/board/boardContentsList.do?board_id=3',
    '한국벤처투자': 'https://www.kvic.or.kr/notice/kvic-notice/investment-business-notice',
    'MARU': 'https://asan-nanum.org/news/notice/',
    '스파크클로': 'https://www.sparkclaw.co.kr/',
    '프라이머': 'https://www.primer.kr/apply',
    '바른동행': 'https://apply.koreainvestment.ac/',
    '스파크랩': 'https://sparklabs.co.kr/kr/program',
    '매쉬업벤처스': 'https://www.mashupventures.co/apply/',
    '퓨처플레이': 'https://futureplay.co/contact',
    '카카오벤처스': 'https://www.kakao.vc/contact',
    '앤틀러코리아': 'https://asia.antler.co/korea',
    '와우테일': 'https://wowtale.net/feed/',
    '플래텀': 'https://platum.kr/feed',
    '벤처스퀘어': 'https://www.venturesquare.net/feed',
    '스타트업레시피': 'https://startuprecipe.co.kr/feed',
}
tls = ssl.create_default_context()
tls.set_ciphers('DEFAULT@SECLEVEL=1')  # 일부 공공기관 서버가 옛 암호 방식만 받는다. 인증서 확인은 그대로 한다


def visit(site):
    name, url = site
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=20, context=tls) as r:
            code, body = r.status, r.read(5_000_000)
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read(5_000_000)
    except Exception as e:
        return f'{name} | 접속 안 됨 | {type(e).__name__}: {e}'
    title = re.search(r'<title[^>]*>\s*([^<]{0,60})', body.decode('utf-8', 'replace'))
    return f'{name} | {code} | {len(body) // 1024}KB | {title[1].strip() if title else ""}'


with ThreadPoolExecutor(6) as pool:
    lines = list(pool.map(visit, SITES.items()))
print('\n'.join(lines))
if os.environ.get('GITHUB_ACTIONS'):
    print('::notice title=reach::' + '%0A'.join(x.replace('%', '%25') for x in lines))
