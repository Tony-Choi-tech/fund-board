"""GitHub에서 공고를 모은 뒤 새 공고를 저절로 요약한다. 설계는 docs/05-요약-설계.md

회사 조건과 제외 표시는 비공개 저장소의 marks.json에서 읽고, 요약은 같은 곳의 summaries.json에, 읽은 공고 본문은 bodies.json에 둔다.
실행 기록은 누구나 볼 수 있다. 건수만 남기고 제목, 주소, 회사 조건은 남기지 않는다.
쓰는 법: python -m app.auto <DB 파일>
"""
import base64
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import anthropic

from .collect import now
from .fetch import api_key, fetch
from .publish import marks_from
from .summary import choose, keep, load, papers_of, run

API = 'https://api.github.com'
MOST = 40  # 한 번에 요약할 건수. 남은 것은 다음 수집 때 한다
STEP = 10  # 이만큼 요약할 때마다 저장소에 올린다. 도중에 끊겨도 쓴 돈과 요약이 남는다
EMPTY = {'region': '', 'founded': '', 'trades': [], 'words': '', 'avoid': '', 'also': []}


class Store:
    """비공개 저장소의 JSON 파일들."""

    def __init__(self, repo, token):
        self.repo, self.token = repo, token

    def _call(self, name, body=None, kind='application/vnd.github+json'):
        request = urllib.request.Request(f'{API}/repos/{self.repo}/contents/{name}', body and json.dumps(body).encode(), method='PUT' if body else 'GET',
                                         headers={'Authorization': f'Bearer {self.token}', 'Accept': kind, 'User-Agent': 'fund-board'})
        with urllib.request.urlopen(request, timeout=60) as r:
            return r.read()

    def _sha(self, name):
        try:
            return json.loads(self._call(name))['sha']
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def read(self, name):
        """아직 없는 파일이면 None."""
        try:
            return json.loads(self._call(name, kind='application/vnd.github.raw+json'))  # 이 방식이라야 1MB가 넘어도 읽힌다
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def write(self, name, doc):
        content = base64.b64encode(json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode()).decode()
        for left in (3, 2, 1, 0):
            sha = self._sha(name)
            try:
                return self._call(name, {'message': '요약', 'content': content, **({'sha': sha} if sha else {})})
            except urllib.error.HTTPError as e:
                if e.code not in (409, 422) or not left:  # 같은 순간에 누가 표시를 저장했다. 이 파일은 여기서만 쓰므로 그대로 다시 올린다
                    raise


def tidy(doc, bodies, marks, at):
    """마감이 지난 공고의 요약과 본문을 지운다. 관심, 지원함, 메모, 고친 마감이 있으면 남긴다."""
    for url, e in list(doc['items'].items()):
        mine = marks.get(f'0 {url}', {})
        if e['due'] < (at if 'T' in e['due'] else at[:10]) and not any(mine.get(k) for k in ('star', 'applied', 'memo', 'my_due')):
            del doc['items'][url]
    for url in bodies.keys() - doc['items'].keys():
        del bodies[url]


def work(path, store, client, at, read=fetch):
    """남길 말을 돌려준다. 누구나 보는 기록에 남으므로 건수만 적는다."""
    shared = store.read('marks.json')
    if not shared or not shared.get('companies'):  # 조건이 없으면 모든 공고가 맞는 것이 되어 돈을 헛되이 쓴다
        return '저장된 회사 조건을 읽지 못해 요약하지 않음'
    marks, bodies = shared['marks'], store.read('bodies.json') or {}
    hidden = lambda i: any(marks.get(f'0 {url}', {}).get('hidden') for url in (i['url'], *(a['url'] for a in i['also'])))
    with tempfile.TemporaryDirectory() as box:
        file = Path(box) / 's.json'
        doc = store.read('summaries.json') or load(file)
        tidy(doc, bodies, marks, at)
        keep(file, doc)
        chosen = choose(path, doc['items'], at, [{**EMPTY, **c} for c in shared['companies']], hidden)
        made, stopped, papers = 0, '', papers_of(chosen[:MOST], at)
        for n in range(0, min(MOST, len(chosen)), STEP):
            some = chosen[n:min(n + STEP, MOST)]
            got, stopped = run(some, file, client, at, read, papers)
            doc = load(file)
            done = [i['url'] for i in some if i['url'] in got and 'line' in doc['items'].get(i['url'], {})]
            made += len(done)
            bodies.update({url: got[url] for url in done})
            store.write('summaries.json', doc)
            store.write('bodies.json', bodies)
            if stopped:
                break
    return f"요약할 공고 {len(chosen)}건 가운데 {made}건 요약, 이번 달 쓴 돈 {doc['spent'].get(at[:7], 0):.2f}달러" + (f", 멈춤({stopped.split(':')[0]})" if stopped else '')


def main():
    where, key = marks_from(os.environ), api_key('ANTHROPIC_API_KEY')
    if not where or not key:
        return print('요약 열쇠가 없어 건너뜀')
    try:
        print(work(Path(sys.argv[1]), Store(**where), anthropic.Anthropic(api_key=key), now()))
    except Exception as e:  # 오류 글에 주소나 조건이 섞일 수 있어 종류만 남긴다
        sys.exit(f"요약하지 못함: {type(e).__name__} {getattr(e, 'code', '')}")


if __name__ == '__main__':
    main()
