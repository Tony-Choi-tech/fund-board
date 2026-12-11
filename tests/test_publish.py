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
          '멘토 모집', 'Startup Korea Special Visa', '통합공고', '전통시장 활성화 지원사업', '중소기업·소상공인 AI 바우처', '2027 코스모프로프 전시회', '메타버스 기업 모집',
          '업력 7년 이내 창업기업 모집', '예비창업패키지 모집', '예비·초기 창업기업 모집', 'Daily MAIN 소식', '중소기업 ai바우처', '농식품 바우처', '장애인 창업 컨설팅', '교육생 모집']
TARGETS = [None, '', '소상공인', '장애인기업', '업력 7년 미만 / 설명', '업력 10년 미만 / 기업만 / 업력 1년 미만', '예비 창업자만 / 설명', '업력 10년 미만 / 개인, 학교만 / 설명', '창업 후 3년 미만 또는 신산업 7년 이내']
COMPANIES = [check_company(c) for c in (
    {'name': '가'}, {'name': '나', 'region': '서울', 'founded': '2025-05-20', 'trades': ['AI·소프트웨어'], 'words': 'AI, 바우처, (주)'},
    {'name': '다', 'region': '부산', 'founded': '2016-12-31', 'trades': ['화장품·패션'], 'avoid': '메타버스, C++', 'also': ['운영기관 모집', '입찰']},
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

    def test_private_sources_stay_on_this_pc(self):
        names = {s['id'] for s in publish.data(self.db)['status']['sources']}
        self.assertFalse(names & {'nipa', 'platum', 'wowtale', 'venturesquare', 'startuprecipe'})
        self.put(Item('nipa', '가기관', '가 공고', 'https://a.kr/1', 'gov', 'always'))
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
