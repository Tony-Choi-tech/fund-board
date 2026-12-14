// 웹에서는 서버 대신 이 파일이 답한다. 회사 조건과 표시는 이 브라우저에만 저장하고 어디에도 보내지 않는다
import { foldReason, foundWords, split } from './match.js';

const EMPTY = { region: '', founded: '', trades: [], words: '', avoid: '', also: [] };
const FACTS = ['my_due', 'my_kind'];  // 공고의 사실을 바로잡은 것이라 모든 회사가 함께 쓴다. 회사 번호 0으로 담는다
const NONE = { star: 0, applied: 0, hidden: 0, memo: '', my_due: '', my_kind: '' };
const read = (key, empty) => JSON.parse(localStorage.getItem(key)) ?? empty;
const write = (key, value) => localStorage.setItem(key, JSON.stringify(value));
const companies = () => read('companies', [{ id: 1, name: '내 회사', ...EMPTY }]);
const urls = i => [i.url, ...i.also.map(a => a.url)];  // 번호는 다시 모으면 바뀔 수 있어 주소로 알아본다

let data;
let shown = [];
class Locked extends Error { name = 'Locked'; }

async function load() {
  const r = await fetch('data.bin', { cache: 'no-cache' });
  if (!r.ok) throw new Error('공고를 읽지 못함');
  const sealed = await r.arrayBuffer();
  try {
    const key = atob((localStorage.getItem('key') || '').replaceAll('-', '+').replaceAll('_', '/'));
    const lock = await crypto.subtle.importKey('raw', Uint8Array.from(key, c => c.charCodeAt(0)), 'AES-GCM', false, ['decrypt']);
    const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: sealed.slice(0, 12) }, lock, sealed.slice(12));
    data = await new Response(new Blob([plain]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
  } catch {
    throw new Locked('초대 주소가 맞지 않음');
  }
}

const keep = address => {
  const key = address.match(/key=([\w-]{43})/)?.[1];
  if (key) localStorage.setItem('key', key);
};

/** 초대 주소로 들어왔으면 열쇠를 기억하고, 아니면 초대 주소를 물어본다. 공고가 열릴 때까지 기다린다. */
export async function enter(box) {
  keep(location.hash);
  if (location.hash.includes('key=')) history.replaceState(null, '', location.pathname);  // 화면을 남에게 보여 줘도 열쇠가 보이지 않게 한다
  const locked = () => load().then(() => false, e => e instanceof Locked);
  if (!await locked()) return;
  box.showModal();
  await new Promise(done => {
    box.onclose = () => box.showModal();
    box.querySelector('form').onsubmit = async e => {
      e.preventDefault();
      keep(e.target.elements.address.value);
      if (await locked()) { box.querySelector('.saved').textContent = '맞지 않는 주소임. 받은 주소를 처음부터 끝까지 붙여 넣을 것'; return; }
      box.onclose = null;
      box.close();
      done();
    };
  });
}

function board(wanted) {
  const now = new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 16), today = now.slice(0, 10);
  const known = companies(), company = known.find(c => c.id === wanted) || known[0];
  const marks = read('marks', {}), here = new Set(data.items.flatMap(urls));
  // 표시해 둔 공고는 마감되어 자료에서 빠져도 남긴다
  const gone = Object.entries(read('kept', {})).filter(([url]) => !here.has(url)).map(([, item], n) => ({ ...item, id: -1 - n }));
  shown = [...data.items, ...gone].map(one => {
    const i = { ...one, ...NONE };
    for (const url of urls(i).reverse()) for (const who of [0, company.id]) Object.assign(i, marks[`${who} ${url}`]);
    if (i.my_due) Object.assign(i, { due_type: 'date', due: i.my_due });
    if (i.my_kind) i.kind = i.my_kind;
    i.ended = i.due_type === 'date' && i.due < (i.due.includes('T') ? now : today);
    i.new = i.fresh && i.first_seen.slice(0, 10) === today;
    i.words = foundWords(i, company);
    i.fold = foldReason(i, company, today, data.rules) || (i.old ? '올린 지 60일 지남' : '');
    return i;
  }).filter(i => i.star || i.applied || i.memo || i.my_due || (i.id > 0 && !i.ended));
  return { now, company: company.id, items: shown };
}

function mark({ id, company, ...fields }) {
  const item = shown.find(i => i.id === id), marks = read('marks', {}), kept = read('kept', {});
  if (!item) throw new Error('없는 공고');
  for (const url of urls(item)) {
    for (const [k, v] of Object.entries(fields)) {
      const key = `${FACTS.includes(k) ? 0 : company} ${url}`;
      marks[key] = { ...marks[key], [k]: v };
    }
  }
  kept[item.url] ??= data.items.find(i => i.id === id);
  write('kept', kept);
  write('marks', marks);
  return { ok: true };
}

function save({ id, ...given }) {
  const known = companies(), name = given.name.trim();
  if (!name) throw new Error('회사 이름을 적어야 함');
  const clean = { ...given, name, words: split(given.words).join(', '), avoid: split(given.avoid).join(', ') };
  id ??= Math.max(...known.map(c => c.id)) + 1;
  write('companies', [...known.filter(c => c.id !== id), { id, ...clean }].sort((a, b) => a.id - b.id));
  return { id };
}

function drop({ id }) {
  write('companies', companies().filter(c => c.id !== id));
  write('marks', Object.fromEntries(Object.entries(read('marks', {})).filter(([key]) => !key.startsWith(`${id} `))));
  return { ok: true };
}

let asked = null;  // 이 화면에서 수집을 부탁한 때와 그때의 마지막 수집 시각
const collecting = () => !!asked && Date.now() - asked.at < 600000 && asked.last === data.status.last;

/** GitHub에 지금 모아 달라고 부탁한다. 모은 것은 초대받은 모두의 화면에 반영된다. */
async function collect() {
  if (collecting()) return { started: true };
  await load();  // 토큰을 바꿔 올렸을 수 있으니 새로 읽는다
  const run = data.status.run;
  if (!run) throw new Error('이 화면에서는 수집을 시작할 수 없음');
  if (Date.now() + 9 * 36e5 - Date.parse(`${data.status.last}Z`) < 600000) return { started: false };  // 방금 모았으면 다시 모으지 않는다
  const r = await fetch(`https://api.github.com/repos/${run.repo}/actions/workflows/publish.yml/dispatches`, {
    method: 'POST', headers: { Authorization: `Bearer ${run.token}`, Accept: 'application/vnd.github+json' }, body: JSON.stringify({ ref: 'main' }),
  }).catch(() => { throw new Error('GitHub에 닿지 못함. 잠시 뒤 다시 눌러 볼 것'); });
  if (!r.ok) throw new Error([401, 403, 404].includes(r.status) ? '수집 열쇠가 끝났거나 맞지 않음. 관리자에게 알릴 것' : `GitHub가 ${r.status} 오류를 돌려줌`);
  asked = { at: Date.now(), last: data.status.last };
  return { started: true };
}

export async function ask(path, body) {
  const [what, query] = path.split('?');
  if (what === '/api/status' || !data) await load();
  if (what === '/api/collect') return collect();
  if (what === '/api/items') return board(Number(new URLSearchParams(query).get('company')));
  if (what === '/api/mark') return mark(body);
  if (what === '/api/company') return save(body);
  if (what === '/api/company/delete') return drop(body);
  return { ...data.status, run: !!data.status.run, companies: companies(), collecting: collecting(), untouched: !localStorage.getItem('companies'),
    choices: { region: Object.keys(data.rules.regions), trades: Object.keys(data.rules.trades), also: data.rules.also } };
}
