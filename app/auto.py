"""GitHub에서 공고를 모은 뒤 새 공고를 저절로 요약한다. 설계는 docs/05-요약-설계.md

먼저 값싼 AI가 자격과 관심을 보고 안 맞는 공고를 버린다(sift.py). 남은 것 가운데 마감이 이틀 안인 공고는 바로 요약하고, 나머지는 반값인 배치로 맡겨 다음 수집 때 찾아온다(Tony 결정 2026-12-17).
회사 조건과 제외 표시는 비공개 저장소의 marks.json에서 읽고, 요약은 같은 곳의 summaries.json에, 읽은 공고 본문은 bodies.json에, 맡겨 둔 공고는 batch.json에 둔다.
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
from datetime import date, timedelta
from pathlib import Path

import anthropic

from .collect import now
from .fetch import api_key, fetch
from .publish import marks_from
from . import sift
from .summary import MONTH_LIMIT, TRIES, choose, hand, keep, load, pack, papers_of, run, take

API = 'https://api.github.com'
SOON = 2  # 마감까지 이만큼 남았으면 배치를 기다리지 않는다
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
        left = 'batch' in doc
        waiting, found = (store.read('batch.json') or {}) if left else {}, {}
        if left:
            try:
                found = take(client, doc, waiting, at)
            except (OSError, anthropic.APIError):  # 잠깐 끊긴 것이면 다음 수집 때 다시 찾는다
                found = None
        tidy(doc, bodies, marks, at)
        if found is not None:
            bodies.update({url: text for url, text in found.items() if url in doc['items']})
            if left:
                store.write('bodies.json', bodies)
                store.write('summaries.json', doc)  # 쓴 돈과 '맡겨 둔 것 없음'이 함께 적혀야 같은 배치를 두 번 세지 않는다
            waiting = {}
        keep(file, doc)
        away = {w['url'] for w in waiting.values()}
        known = [{**EMPTY, **c} for c in shared['companies']]
        system = sift.rules(known)
        fresh = [i for i in choose(path, doc['items'], at, known, hidden, sift.stamp(system)) if i['url'] not in away][:sift.MOST]
        papers = papers_of([i for i in fresh if i['url'] not in bodies], at)
        texts, seen, stopped = sift.sift(fresh, file, client, at, system, bodies, read, papers)
        doc = load(file)
        mine = lambda i: doc['items'].get(i['url'], {})
        kept = [i for i in fresh if mine(i).get('judge') == sift.stamp(system) and not mine(i)['skip']]
        same = sift.twins(kept, doc)
        for url in same:
            doc['items'][url].update(skip='같은 공고', why='')
        dropped = sum(bool(mine(i).get('skip')) for i in fresh)
        keep(file, doc)
        if fresh:
            store.write('summaries.json', doc)
        chosen = [i for i in kept if i['url'] in texts and i['url'] not in same and 'line' not in mine(i) and mine(i)['fails'] < TRIES]
        soon = (date.fromisoformat(at[:10]) + timedelta(SOON)).isoformat()
        hurry, rest = [i for i in chosen[:MOST] if i['due'][:10] <= soon], [i for i in chosen[:MOST] if i['due'][:10] > soon]
        if 'batch' in doc:  # 배치는 한 번에 하나만 맡긴다
            rest = []
        made, sent = 0, {}
        for n in range(0, 0 if stopped else len(hurry), STEP):
            some = hurry[n:n + STEP]
            got, stopped = run(some, file, client, at, known=texts)
            doc = load(file)
            done = [i['url'] for i in some if i['url'] in got and 'line' in doc['items'].get(i['url'], {})]
            made += len(done)
            bodies.update({url: got[url] for url in done})
            store.write('summaries.json', doc)
            store.write('bodies.json', bodies)
            if stopped:
                break
        for n in range(0, 0 if stopped else len(rest), STEP):
            if not pack(doc, rest[n:n + STEP], texts, at, sent):
                stopped = f'이번 달 한도 {MONTH_LIMIT}달러에 닿아 요약을 멈춤'
                break
        if sent:
            store.write('batch.json', sent)  # 먼저 적어 둬야 맡긴 뒤 끊겨도 무엇을 맡겼는지 안다
            try:
                hand(client, doc, sent)
            except (OSError, anthropic.APIError) as e:
                sent, stopped = {}, f'배치를 맡기지 못함: {e}'
        if rest:
            store.write('summaries.json', doc)
    return f"새로 가린 공고 {seen}건 가운데 {dropped}건 버림, 요약할 공고 {len(chosen)}건 가운데 {made}건 요약, 배치로 {len(sent)}건 맡김, 맡긴 것 {len(found or {})}건 찾아옴, 아직 기다리는 것 {len(waiting)}건, 이번 달 쓴 돈 {doc['spent'].get(at[:7], 0):.2f}달러" + (f", 멈춤({stopped.split(':')[0]})" if stopped else '')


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
