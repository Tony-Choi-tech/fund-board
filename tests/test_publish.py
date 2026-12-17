import base64
import gzip
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import publish
from app.collect import now
from app.match import ALSO, REGIONS, TRADES, check_company, fold_reason, found_words
from app.store import Item, open_db, save

ROOT = Path(__file__).parent.parent
NODE = shutil.which('node')
KEY = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip('=')
TITLES = ['운영 파트너 모집', '[경남] 원스톱 지원센터', '[서울ㆍ경기] 창업 지원', '청년 채용 지원사업 참여기업 모집', '직원 채용', '용역 입찰 공고', '창업중심대학 주관기관 모집',
          '멘토 모집', '중소벤처기업부 소상공인 자금', 'Startup Korea Special Visa', '통합공고', '전통시장 활성화 지원사업', '중소기업·소상공인 AI 바우처', '2027 코스모프로프 전시회', '메타버스 기업 모집',
          '업력 7년 이내 창업기업 모집', '예비창업패키지 모집', '예비·초기 창업기업 모집', 'Daily MAIN 소식', '중소기업 ai바우처', '농식품 바우처', '장애인 창업 컨설팅', '교육생 모집']
TARGETS = [None, '', '소상공인', '장애인기업', '업력 7년 미만 / 설명', '업력 10년 미만 / 기업만 / 업력 1년 미만', '예비 창업자만 / 설명', '업력 10년 미만 / 개인, 학교만 / 설명', '창업 후 3년 미만 또는 신산업 7년 이내']
COMPANIES = [check_company(c) for c in (
    {'name': '가'}, {'name': '나', 'region': '서울', 'founded': '2025-05-20', 'trades': ['AI·소프트웨어'], 'words': 'AI, 바우처, (주)'},
    {'name': '다', 'region': '부산', 'founded': '2016-12-31', 'trades': ['화장품·패션'], 'avoid': '메타버스, C++, 소상공인', 'also': ['운영기관 모집', '입찰']},
    {'name': '라', 'trades': ['소상공인·전통시장'], 'also': list(ALSO)})]


def node(code, given):
    """web/ 안의 코드를 node로 돌려 본다."""
    done = subprocess.run([NODE, '--input-type=module', '-e', code], input=json.dumps(given), cwd=ROOT / 'web', capture_output=True, encoding='utf-8')
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, 'node가 있을 때만 견준다')
class SameAnswer(unittest.TestCase):
    def test_browser_and_python_agree(self):
        real = ROOT / 'data' / 'board.sqlite3'
        found = [{'title': t, 'target': g, 'region': r, 'source': s, 'summary': ''} for t in TITLES for g in TARGETS for r in ('', '부산', '전국') for s in ('kised', 'sba', 'bizinfo')]
        if real.exists():  # 이 PC에서는 모아 둔 공고 전체로도 견준다
            with closing(open_db(real)) as db:
                found += [dict(r) for r in db.execute('SELECT title, target, region, source, summary FROM item')]
        today = date(2026, 12, 30)
        want = [[fold_reason(i, c, today), found_words(i, c)] for c in COMPANIES for i in found]
        got = node('''import { foldReason, foundWords } from './match.js'; import { readFileSync } from 'node:fs';
            const { found, companies, rules } = JSON.parse(readFileSync(0, 'utf8'));
            console.log(JSON.stringify(companies.flatMap(c => found.map(i => [foldReason(i, c, '2026-12-30', rules), foundWords(i, c)]))))''',
                   {'found': found, 'companies': COMPANIES, 'rules': {'regions': REGIONS, 'trades': TRADES, 'also': ALSO}})
        pairs = [(c['name'], i) for c in COMPANIES for i in found]
        self.assertEqual([(p, w, g) for p, w, g in zip(pairs, want, got, strict=True) if w != g], [])


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / 'board.sqlite3'

    def put(self, *found, at=None):
        with closing(open_db(self.db)) as db:
            save(db, found, at or now())

    def test_folder_has_screen_and_notices(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always', summary='설명'),
                 Item('bizinfo', '나기관', '나 공고', 'https://b.kr/1', 'gov', 'always', summary='줄인 설명'))
        made = publish.build(self.db, self.dir / 'out', KEY)
        self.assertEqual([i['summary'] for i in made['items']], ['설명', ''])
        sealed = (self.dir / 'out' / 'data.bin').read_bytes()
        self.assertEqual(json.loads(gzip.decompress(AESGCM(bytes(range(32))).decrypt(sealed[:12], sealed[12:], None))), json.loads(json.dumps(made)))
        for f in (self.dir / 'out').rglob('*.*'):  # 열쇠 없이 읽을 수 있는 곳에 공고나 열쇠가 남으면 안 된다
            self.assertFalse('나기관'.encode() in f.read_bytes() or KEY.encode() in f.read_bytes(), f.name)
        self.assertIn('data-web', (self.dir / 'out' / 'index.html').read_text('utf-8'))
        for name in ('app.js', 'match.js', 'local.js', 'vendor/three.module.js'):
            self.assertTrue((self.dir / 'out' / name).exists(), name)
        self.assertNotIn('companies', made['status'])

    def test_run_token_rides_locked_with_the_notices(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
        token = 'github_pat_' + 'A1b2' * 10
        run = publish.run_from({'GITHUB_REPOSITORY': 'me/board', 'RUN_TOKEN': f' {token}\n'})
        self.assertEqual(run, {'repo': 'me/board', 'token': token})
        self.assertEqual(publish.build(self.db, self.dir / 'out', KEY, run)['status']['run'], run)
        for f in (self.dir / 'out').rglob('*.*'):
            self.assertNotIn(token.encode(), f.read_bytes(), f.name)
        self.assertIsNone(publish.run_from({'GITHUB_REPOSITORY': 'me/board'}))
        self.assertIsNone(publish.build(self.db, self.dir / 'out', KEY)['status']['run'])
        for broad in ('ghp_' + 'a' * 36, 'github_pat_short', 'anything'):
            with self.assertRaises(ValueError, msg=broad):
                publish.run_from({'GITHUB_REPOSITORY': 'me/board', 'RUN_TOKEN': broad})

    @unittest.skipUnless(NODE, 'node가 있을 때만 돌린다')
    def test_collect_button_asks_github_once(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
        made = publish.data(self.db)
        got = node('''import { readFileSync } from 'node:fs';
            const { data, key } = JSON.parse(readFileSync(0, 'utf8')), box = { key }, out = { calls: [] };
            globalThis.localStorage = { getItem: k => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
            const raw = Buffer.from(key, 'base64url'), iv = new Uint8Array(12);
            let answer = 204;
            globalThis.fetch = async (url, how) => {
              if (url !== 'data.bin') { out.calls.push([url, how.method, how.headers.Authorization, how.body]); return { ok: answer < 300, status: answer }; }
              const packed = await new Response(new Blob([JSON.stringify(data)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
              const k = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
              return { ok: true, arrayBuffer: async () => new Uint8Array(Buffer.concat([iv, Buffer.from(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, packed))])).buffer };
            };
            const { ask } = await import('./local.js');
            const kst = ms => new Date(Date.now() + 9 * 36e5 - ms).toISOString().slice(0, 16);
            const say = p => p.then(r => r, e => e.message);
            out.none = await say(ask('/api/collect', {}));
            data.status.run = { repo: 'me/board', token: 'github_pat_x' };
            data.status.last = kst(60000);
            out.fresh = await say(ask('/api/collect', {}));
            data.status.last = kst(3600000);
            answer = 401;
            out.refused = await say(ask('/api/collect', {}));
            answer = 204;
            out.started = await say(ask('/api/collect', {}));
            out.again = await say(ask('/api/collect', {}));
            const seen = await ask('/api/status');
            out.during = [seen.collecting, seen.run];
            data.status.last = kst(0);
            out.after = (await ask('/api/status')).collecting;
            console.log(JSON.stringify(out));''', {'data': {**made, 'status': {**made['status'], 'run': None}}, 'key': KEY})
        self.assertEqual(got['none'], '이 화면에서는 수집을 시작할 수 없음')
        self.assertEqual(got['fresh'], {'started': False})
        self.assertIn('수집 열쇠', got['refused'])
        self.assertEqual((got['started'], got['again']), ({'started': True}, {'started': True}))
        call = ['https://api.github.com/repos/me/board/actions/workflows/publish.yml/dispatches', 'POST', 'Bearer github_pat_x', '{"ref":"main"}']
        self.assertEqual(got['calls'], [call, call])  # 거절된 한 번과 받아들여진 한 번. 모으는 중에 또 눌러도 다시 부탁하지 않는다
        self.assertEqual((got['during'], got['after']), ([True, True], False))

    @unittest.skipUnless(NODE, 'node가 있을 때만 돌린다')
    def test_open_screen_catches_up_a_missed_time_once(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
        made = publish.data(self.db)
        made['status']['run'] = {'repo': 'me/board', 'token': 'github_pat_x'}
        # (지금, 마지막 수집, GitHub의 최근 실행) -> 부탁한 횟수, 모으는 중으로 보이는지. 시각은 한국 시각
        cases = [(['2026-12-16T12:05', '2026-12-16T05:26', ['2026-12-16T05:24', 'completed']], [1, True]),
                 (['2026-12-16T12:05', '2026-12-16T11:52', ['2026-12-16T11:50', 'completed']], [0, False]),
                 (['2026-12-16T11:55', '2026-12-16T10:25', ['2026-12-16T10:20', 'completed']], [0, False]),
                 (['2026-12-16T12:05', '2026-12-16T05:26', ['2026-12-16T12:03', 'in_progress']], [0, True]),
                 (['2026-12-16T12:05', '2026-12-16T05:26', ['2026-12-16T12:01', 'completed']], [0, False]),
                 (['2026-12-16T07:00', '2026-12-15T18:03', ['2026-12-15T18:00', 'completed']], [1, True]),
                 (['2026-12-16T07:00', '2026-12-15T20:53', ['2026-12-15T20:50', 'completed']], [0, False]),
                 (['2026-12-16T12:05', '2026-12-16T05:26', None], [0, False])]
        for given, want in cases:
            got = node("""import { readFileSync } from 'node:fs';
                const { data, key, given: [at, last, newest] } = JSON.parse(readFileSync(0, 'utf8')), box = { key };
                const real = t => Date.parse(`${t}Z`) - 9 * 36e5;
                Date.now = () => real(at);
                data.status.last = last;
                globalThis.localStorage = { getItem: k => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
                const raw = Buffer.from(key, 'base64url'), iv = new Uint8Array(12);
                let sent = 0;
                globalThis.fetch = async (url, how) => {
                  if (url.endsWith('/dispatches')) { sent++; return { ok: true, status: 204 }; }
                  if (url.includes('/runs?')) {
                    if (!newest) throw new Error('닿지 못함');
                    return { ok: true, json: async () => ({ workflow_runs: [{ created_at: new Date(real(newest[0])).toISOString(), status: newest[1] }] }) };
                  }
                  const packed = await new Response(new Blob([JSON.stringify(data)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
                  const k = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
                  return { ok: true, arrayBuffer: async () => new Uint8Array(Buffer.concat([iv, Buffer.from(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, packed))])).buffer };
                };
                const { ask } = await import('./local.js');
                await ask('/api/status');
                const seen = await ask('/api/status');  // 다시 물어도 한 번만 부탁한다
                console.log(JSON.stringify([sent, seen.collecting]));""", {'data': made, 'key': KEY, 'given': given})
            self.assertEqual(got, want, given)

    def test_marks_token_points_at_the_private_twin(self):
        token = 'github_pat_' + 'A1b2' * 10
        self.assertEqual(publish.marks_from({'GITHUB_REPOSITORY': 'me/board', 'MARK_TOKEN': token}), {'repo': 'me/board-marks', 'token': token})
        self.assertIsNone(publish.marks_from({'GITHUB_REPOSITORY': 'me/board'}))
        with self.assertRaises(ValueError):
            publish.marks_from({'GITHUB_REPOSITORY': 'me/board', 'MARK_TOKEN': 'ghp_' + 'a' * 36})

    @unittest.skipUnless(NODE, 'node가 있을 때만 돌린다')
    def test_two_people_share_marks(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'date', due='2099-01-01'),
                 Item('kised', '나기관', '나 공고', 'https://a.kr/2', 'gov', 'always'), at='2026-12-01T09:00')
        made = publish.data(self.db)
        made['status']['marks'] = {'repo': 'me/board-marks', 'token': 'github_pat_x'}
        got = node(r"""import { readFileSync } from 'node:fs';
            const { data, key } = JSON.parse(readFileSync(0, 'utf8')), out = {};
            const tony = { key, marks: JSON.stringify({ '1 https://a.kr/1': { star: 1 } }) }, mate = { key };
            let box = tony;
            globalThis.localStorage = { getItem: k => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
            const raw = Buffer.from(key, 'base64url'), iv = new Uint8Array(12), far = { doc: null, sha: 0, clash: 0, refuse: 0, puts: 0 };
            globalThis.fetch = async (url, how) => {
              if (url === 'data.bin') {
                const packed = await new Response(new Blob([JSON.stringify(data)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
                const k = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
                return { ok: true, arrayBuffer: async () => new Uint8Array(Buffer.concat([iv, Buffer.from(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, packed))])).buffer };
              }
              if (url !== 'https://api.github.com/repos/me/board-marks/contents/marks.json' || how.headers.Authorization !== 'Bearer github_pat_x') throw new Error(url);
              if (how.method === 'GET') return far.doc === null ? { ok: false, status: 404 } : { ok: true, status: 200, json: async () => ({ content: Buffer.from(far.doc).toString('base64').replace(/(.{60})/g, '$1\n'), sha: `${far.sha}` }) };
              const sent = JSON.parse(how.body);
              if (far.refuse) return { ok: false, status: 401 };
              if (far.clash-- > 0 || (far.doc !== null && sent.sha !== `${far.sha}`)) return { ok: false, status: 409 };
              far.doc = Buffer.from(sent.content, 'base64').toString();
              far.sha++;
              far.puts++;
              return { ok: true, status: 200 };
            };
            const { ask } = await import('./local.js');
            const see = async () => Object.fromEntries((await ask('/api/items?company=1')).items.map(i => [i.url.slice(-1), [i.star, i.hidden, i.memo, i.by]]));
            const id = async n => (await ask('/api/items?company=1')).items.find(i => i.url.endsWith(n)).id;
            const status = await ask('/api/status');
            out.status = [status.marks, status.together, JSON.stringify(status).includes('github_pat')];
            far.clash = 1;  // 동료가 같은 순간에 저장한 것처럼 한 번 어긋난다
            await ask('/api/mark', { id: await id('2'), company: 1, by: 'panda', hidden: 1 });
            box = mate;
            out.mate = await see();
            await ask('/api/mark', { id: await id('1'), company: 1, by: 'axl', memo: '한글 메모' });
            box = tony;
            out.tony = await see();
            out.puts = far.puts;
            await ask('/api/company', { id: 1, name: '우리 회사', region: '', founded: '', trades: [], words: 'AI', avoid: '', also: [] });
            box = mate;
            out.co = (await ask('/api/status')).companies.map(c => [c.id, c.name, c.words]);  // 회사 조건도 동료에게 간다
            box = tony;
            far.refuse = 1;
            out.refused = await ask('/api/mark', { id: await id('1'), company: 1, by: 'panda', star: 0 }).then(() => 'saved', e => e.message);
            out.kept = (await see())['1'][0];  // 저장하지 못한 표시는 화면에서도 되돌린다
            console.log(JSON.stringify(out));""", {'data': made, 'key': KEY})
        self.assertEqual(got['status'], [True, 'on', False])
        self.assertEqual(got['mate'], {'1': [1, 0, '', {}], '2': [0, 1, '', {'hidden': 'panda'}]})  # 예전에 이 브라우저에만 있던 관심도 합쳐진다
        self.assertEqual(got['tony'], {'1': [1, 0, '한글 메모', {'memo': 'axl'}], '2': [0, 1, '', {'hidden': 'panda'}]})
        self.assertEqual(got['puts'], 3)
        self.assertEqual(got['co'], [[1, '우리 회사', 'AI']])
        self.assertIn('표시 열쇠', got['refused'])
        self.assertEqual(got['kept'], 1)

    @unittest.skipUnless(NODE, 'node가 있을 때만 돌린다')
    def test_summaries_come_from_the_private_twin(self):
        self.put(*(Item('kised', '가기관', f'{n} 공고', f'https://a.kr/{n}', 'gov', 'date', due='2099-01-01') for n in (1, 2, 3)), at='2026-12-01T09:00')
        made = publish.data(self.db)
        made['status']['marks'] = {'repo': 'me/board-marks', 'token': 'github_pat_x'}
        far = {'marks.json': {'marks': {}, 'kept': {}, 'companies': [{'id': 1, 'name': '가', 'region': '서울', 'founded': '', 'trades': [], 'words': '', 'avoid': '', 'also': []}]},
               'summaries.json': {'spent': {}, 'items': {'https://a.kr/1': {'line': '하나', 'area': {'only': ['부산']}}, 'https://a.kr/2': {'line': '둘', 'area': {'only': ['서울', '경기']}, 'judge': 'a', 'skip': '관심', 'why': '강연임'},
                                                         'https://a.kr/3': {'fails': 1, 'error': '그림 공고', 'picture': True}}},
               'bodies.json': {'https://a.kr/1': '본문 하나'}}
        got = node("""import { readFileSync } from 'node:fs';
            const { data, key, far } = JSON.parse(readFileSync(0, 'utf8')), box = { key }, out = {};
            globalThis.localStorage = { getItem: k => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
            const raw = Buffer.from(key, 'base64url'), iv = new Uint8Array(12);
            globalThis.fetch = async (url, how) => {
              if (url === 'data.bin') {
                const packed = await new Response(new Blob([JSON.stringify(data)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
                const k = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
                return { ok: true, arrayBuffer: async () => new Uint8Array(Buffer.concat([iv, Buffer.from(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, packed))])).buffer };
              }
              const doc = far[url.split('/contents/')[1]];
              if (!doc) return { ok: false, status: doc === null ? 500 : 404 };
              return { ok: true, status: 200, json: async () => how.headers.Accept.includes('raw') ? doc : { content: Buffer.from(JSON.stringify(doc)).toString('base64'), sha: '1' } };
            };
            const { ask } = await import('./local.js');
            const see = async () => (await ask('/api/items?company=1')).items.map(i => [i.brief?.line ?? null, i.away, i.picture, i.fold]);
            out.first = await see();
            const id = (await ask('/api/items?company=1')).items.map(i => i.id);
            out.body = [await ask('/api/body', { id: id[0] }), await ask('/api/body', { id: id[1] })];
            far['summaries.json'] = null;  // 잠깐 못 읽어도 먼저 읽은 요약은 그대로 보인다
            out.broken = await see();
            out.why = (await ask('/api/status')).unread;
            delete far['summaries.json'];
            out.none = await see();
            console.log(JSON.stringify(out));""", {'data': made, 'key': KEY, 'far': far})
        self.assertEqual(got['first'], [['하나', True, False, ''], ['둘', False, False, 'AI가 거름: 강연임'], [None, False, True, '']])
        self.assertEqual(got['body'], [{'text': '본문 하나'}, {'text': ''}])
        self.assertEqual(got['broken'], got['first'])
        self.assertIn('요약을 읽지 못함', got['why'])
        self.assertEqual(got['none'], [[None, False, False, '']] * 3)

    def test_private_sources_stay_on_this_pc(self):
        names = {s['id'] for s in publish.data(self.db)['status']['sources']}
        self.assertFalse(names & {'platum', 'wowtale', 'venturesquare', 'startuprecipe'})
        self.assertIn('nipa', names)
        self.put(Item('platum', '가기관', '가 공고', 'https://a.kr/1', 'news', 'none'))
        with self.assertRaises(ValueError):
            publish.build(self.db, self.dir / 'out', KEY)

    def test_nothing_is_made_without_a_proper_key(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
        for bad in ('', 'short', KEY[:-1], KEY + 'A'):
            with self.assertRaises(ValueError, msg=bad):
                publish.build(self.db, self.dir / 'out', bad)
        with mock.patch.dict(os.environ, {'WEB_KEY': ''}), mock.patch.object(publish, 'collect') as run, mock.patch('sys.argv', ['x', str(self.db), str(self.dir / 'out')]):
            self.assertRaises(ValueError, publish.main)
        run.assert_not_called()
        self.assertFalse((self.dir / 'out').exists())

    def test_failed_sources_are_tried_once_more(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
        for failed, times in (['moel'], 2), ([], 1):
            with mock.patch.dict(os.environ, {'WEB_KEY': KEY, 'RUN_TOKEN': '', 'MARK_TOKEN': ''}), mock.patch.object(publish.time, 'sleep'), \
                    mock.patch.object(publish, 'collect', return_value={'new': 0, 'failed': failed}) as run, \
                    mock.patch('builtins.print'), mock.patch('sys.argv', ['x', str(self.db), str(self.dir / 'out')]):
                publish.main()
            self.assertEqual(run.call_count, times)
            if failed:
                self.assertEqual(run.call_args.args[1], failed)

    def test_empty_result_is_not_published(self):
        with self.assertRaises(ValueError):
            publish.build(self.db, self.dir / 'out', KEY)
        self.assertFalse((self.dir / 'out').exists())

    @unittest.skipUnless(NODE, 'node가 있을 때만 돌린다')
    def test_marks_live_in_the_browser(self):
        self.put(Item('kised', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'date', due='2099-01-01'),
                 Item('kised', '나기관', '[부산] 나 공고', 'https://a.kr/2', 'gov', 'always'), at='2026-12-01T09:00')
        got = node('''import { readFileSync } from 'node:fs';
            const { data, key } = JSON.parse(readFileSync(0, 'utf8')), box = { key }, out = {};
            globalThis.localStorage = { getItem: k => box[k] ?? null, setItem: (k, v) => { box[k] = v; } };
            const raw = Buffer.from(key, 'base64url'), iv = new Uint8Array(12);
            globalThis.fetch = async () => {
              const packed = await new Response(new Blob([JSON.stringify(data)]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
              const k = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt']);
              const sealed = Buffer.concat([iv, Buffer.from(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, packed))]);
              return { ok: true, arrayBuffer: async () => new Uint8Array(sealed).buffer };
            };
            const { ask } = await import('./local.js');
            const see = async (c = 1) => Object.fromEntries((await ask(`/api/items?company=${c}`)).items.map(i => [i.url.slice(-1), [i.fold, i.star, i.memo, i.due, i.ended]]));
            out.first = await see();
            out.untouched = (await ask('/api/status')).untouched;
            const id = (await ask('/api/items?company=1')).items[0].id;
            await ask('/api/mark', { id, company: 1, star: 1, memo: '메모' });
            await ask('/api/mark', { id, company: 1, my_due: '2099-02-02' });
            out.marked = await see();
            const made = await ask('/api/company', { name: ' 서울 회사 ', region: '서울', founded: '', trades: [], words: '가, 가', avoid: '', also: [] });
            out.second = await see(made.id);
            out.names = (await ask('/api/status')).companies.map(c => [c.id, c.name, c.words]);
            data.items = data.items.filter(i => !i.url.endsWith('1')).map(i => ({ ...i, id: 77 }));  // 마감되어 자료에서 빠지고 번호도 바뀐다
            await ask('/api/status');
            out.kept = await see();
            await ask('/api/company/delete', { id: 1 });
            out.after = await see();
            box.key = 'A'.repeat(43);
            out.locked = await ask('/api/status').then(() => 'open', e => e.name);
            console.log(JSON.stringify(out));''', {'data': publish.data(self.db), 'key': KEY})
        self.assertEqual(got['locked'], 'Locked')
        self.assertEqual(got['first'], {'1': ['', 0, '', '2099-01-01', False], '2': ['', 0, '', None, False]})
        self.assertTrue(got['untouched'])
        self.assertEqual(got['marked']['1'], ['', 1, '메모', '2099-02-02', False])
        self.assertEqual((got['second']['1'], got['second']['2'][0]), (['', 0, '', '2099-02-02', False], '부산 지역 공고'))
        self.assertEqual(got['names'], [[1, '내 회사', ''], [2, '서울 회사', '가']])
        self.assertEqual(got['kept']['1'], ['', 1, '메모', '2099-02-02', False])
        self.assertEqual(got['after']['1'][:3], ['', 0, ''])


if __name__ == '__main__':
    unittest.main()
