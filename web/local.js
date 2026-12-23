// 웹에서는 서버 대신 이 파일이 답한다. 표시와 회사 조건은 이 브라우저에 저장하고, 함께 쓰기가 켜져 있으면 비공개 저장소에도 보내 초대받은 사람이 같이 쓴다
import { foldReason, foundWords, split } from './match.js';

const EMPTY = { region: '', founded: '', trades: [], words: '', avoid: '', also: [] };
const FACTS = ['my_due', 'my_kind'];  // 공고의 사실을 바로잡은 것이라 모든 회사가 함께 쓴다. 회사 번호 0으로 담는다
const NONE = { star: 0, applied: 0, hidden: 0, memo: '', my_due: '', my_kind: '', by: {} };  // by: 표시마다 누가 남겼는지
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
    i.brief = urls(i).map(url => notes[url]).find(n => n?.line);
    i.picture = !i.brief && urls(i).some(url => notes[url]?.picture);
    const sifted = urls(i).map(url => notes[url]).find(n => n?.judge);
    if (sifted?.skip) i.fold ||= `AI가 거름: ${sifted.why || sifted.skip}`;
    i.away = !!company.region && !!i.brief?.area.only?.length && !i.brief.area.only.includes(company.region);  // 본문에 다른 지역 회사만 된다고 적힌 공고
    return i;
  }).filter(i => i.star || i.applied || i.memo || i.my_due || (i.id > 0 && !i.ended));
  return { now, company: company.id, items: shown };
}

function put(marks, kept, { item, company, fields, by }) {
  for (const url of urls(item)) {
    for (const [k, v] of Object.entries(fields)) {
      const key = `${FACTS.includes(k) ? 0 : company} ${url}`;
      marks[key] = { ...marks[key], [k]: v, by: { ...marks[key]?.by, [k]: by } };
    }
  }
  kept[item.url] ??= item.whole;
}

// ── 함께 쓰는 표시 ─────────────────────────────────────
// 비공개 저장소의 marks.json 하나에 담는다. 회사 번호는 브라우저마다 달라 모두 0으로 담는다
// shortcut: GitHub가 한 번에 1MB까지만 돌려준다(표시 수천 건), 넘으면 파일을 해마다 나눈다
const b64 = s => btoa(Array.from(new TextEncoder().encode(s), b => String.fromCharCode(b)).join(''));
const text = s => new TextDecoder().decode(Uint8Array.from(atob(s.replace(/\s/g, '')), c => c.charCodeAt(0)));
let together = '';  // 빈 글이면 함께 쓰지 않는 화면, 'on'이면 켜짐, 그 밖은 못 쓰는 까닭
let queue = Promise.resolve();  // 저장은 한 번에 하나씩 한다

// ── AI 요약 ────────────────────────────────────────────
// GitHub에서 도는 app/auto.py가 같은 비공개 저장소에 둔다. 여기서는 읽기만 한다
let notes = {};
let unread = '';  // 요약을 읽지 못한 까닭
async function far(name) {
  const m = data.status.marks;
  const r = await fetch(`https://api.github.com/repos/${m.repo}/contents/${name}`, {  // raw라야 1MB가 넘어도 읽힌다. no-cache는 바뀌었을 때만 새로 받는다
    cache: 'no-cache', headers: { Authorization: `Bearer ${m.token}`, Accept: 'application/vnd.github.raw+json' } });
  if (r.status === 404) return {};  // 아직 요약한 적이 없다
  if (!r.ok) throw new Error(`GitHub가 ${r.status} 오류를 돌려줌`);
  return r.json();
}
async function pullNotes() {
  if (!data.status.marks) return;
  try {
    notes = (await far('summaries.json')).items || {};
    unread = '';
  } catch {
    unread = '요약을 읽지 못함. 잠시 뒤 다시 열어 볼 것';
  }
}

async function remote(m, body) {
  const r = await fetch(`https://api.github.com/repos/${m.repo}/contents/marks.json`, {
    method: body ? 'PUT' : 'GET', cache: 'no-store', headers: { Authorization: `Bearer ${m.token}`, Accept: 'application/vnd.github+json' }, body: body && JSON.stringify(body),
  }).catch(() => { throw new Error('GitHub에 닿지 못함. 잠시 뒤 다시 해 볼 것'); });
  if (r.status === 404 && !body) return { doc: { marks: {}, kept: {} } };  // 아직 아무도 표시하지 않았다
  if (!r.ok) throw Object.assign(new Error([401, 403, 404].includes(r.status) ? '표시 열쇠가 끝났거나 맞지 않음. 관리자에게 알릴 것' : `GitHub가 ${r.status} 오류를 돌려줌`), { status: r.status });
  if (body) return {};
  const got = await r.json();
  return { doc: JSON.parse(text(got.content)), sha: got.sha };
}
const send = (m, doc, sha) => remote(m, { message: '표시', content: b64(JSON.stringify(doc)), sha });
const adopt = doc => {
  write('marks', doc.marks);
  write('kept', { ...read('kept', {}), ...doc.kept });
  if (doc.companies?.length) write('companies', doc.companies);  // 회사 조건도 함께 쓴다
};

async function push(m, apply) {
  for (let n = 0; ; n++) {
    const { doc, sha } = await remote(m);
    apply(doc);
    try {
      await send(m, doc, sha);
      return adopt(doc);
    } catch (e) {
      if (![409, 422].includes(e.status) || n > 3) throw e;  // 동료가 같은 순간에 저장했다. 다시 읽어 그 위에 얹는다
      await new Promise(r => setTimeout(r, 500 * 2 ** n));  // 요약을 올리는 중에는 같은 저장소라 몇 초씩 어긋난다. 바로 다시 하면 또 어긋난다
    }
  }
}

async function pull() {
  const m = data.status.marks;
  if (!m) return;
  await queue.catch(() => {});  // 저장하던 것이 끝난 뒤에 읽어야 방금 누른 표시가 되돌아가지 않는다
  try {
    const { doc, sha } = await remote(m);
    let grew = false;
    if (!localStorage.getItem('joined')) {  // 이 브라우저에만 있던 표시를 처음 한 번 합친다
      const mine = Object.entries(read('marks', {}));
      for (const [key, v] of mine) {
        const k = `0 ${key.slice(key.indexOf(' ') + 1)}`;
        doc.marks[k] = { ...v, ...doc.marks[k] };
      }
      doc.kept = { ...read('kept', {}), ...doc.kept };
      grew = mine.length > 0;
    }
    if (localStorage.getItem('joined') !== '2') {  // 이 브라우저에만 있던 회사 조건도 처음 한 번 합친다. 이름이 같으면 이미 있는 것을 둔다
      const theirs = doc.companies || [];
      const add = (localStorage.getItem('companies') ? companies() : []).filter(c => !theirs.some(t => t.name === c.name));
      let next = Math.max(0, ...theirs.map(c => c.id));
      if (add.length) { doc.companies = [...theirs, ...add.map(c => ({ ...c, id: ++next }))]; grew = true; }
    }
    if (grew) await send(m, doc, sha);
    localStorage.setItem('joined', '2');
    adopt(doc);
    together = 'on';
  } catch (e) {
    together = e.message;
  }
}

async function mark({ id, company, by, ...fields }) {
  const item = shown.find(i => i.id === id), marks = read('marks', {}), kept = read('kept', {});
  if (!item) throw new Error('없는 공고');
  const m = data.status.marks, whole = data.items.find(i => i.id === id);
  const change = { item: { url: item.url, also: item.also, whole: m && whole ? { ...whole, summary: '' } : whole }, company: m ? 0 : company, fields, by };
  put(marks, kept, change);
  write('kept', kept);
  write('marks', marks);
  if (m) await (queue = queue.catch(() => {}).then(() => push(m, doc => put(doc.marks, doc.kept, change))));
  return { ok: true };  // 저장하지 못하면 다음에 읽을 때 pull이 이 표시를 되돌린다. 닿지 못해 못 읽은 동안에는 이 브라우저에 남는다
}

// shortcut: 두 사람이 같은 순간에 회사를 추가하면 번호가 겹쳐 하나만 남는다, 쓰는 사람이 늘면 번호를 저장소에서 매긴다
const share = change => {
  const m = data.status.marks;
  return m && (queue = queue.catch(() => {}).then(() => push(m, doc => { doc.companies = change(doc.companies || companies()); })));
};

async function save({ id, ...given }) {
  const known = companies(), name = given.name.trim();
  if (!name) throw new Error('회사 이름을 적어야 함');
  const clean = { ...given, name, words: split(given.words).join(', '), avoid: split(given.avoid).join(', ') };
  id ??= Math.max(...known.map(c => c.id)) + 1;
  const one = list => [...list.filter(c => c.id !== id), { id, ...clean }].sort((a, b) => a.id - b.id);
  write('companies', one(known));
  await share(one);
  return { id };
}

async function drop({ id }) {
  write('companies', companies().filter(c => c.id !== id));
  await share(list => list.filter(c => c.id !== id));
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

/** 지나간 수집 시각 가운데 가장 늦은 것. 그때부터 지금까지 모은 적이 있으면 0. 시각은 모두 한국 시각을 UTC처럼 적은 것이다. */
function missed() {
  const { times, last } = data.status, now = Date.now() + 9 * 36e5, today = new Date(now).toISOString().slice(0, 10);
  if (!times || !last) return 0;
  const at = t => Date.parse(`${today}T${t}Z`);
  const slot = times.map(at).filter(t => t <= now).at(-1) ?? at(times.at(-1)) - 864e5;
  return Date.parse(`${last}Z`) < slot - 600000 ? slot : 0;  // GitHub에는 10분 먼저 예약해 두었다
}

let tried = 0;
/** GitHub의 예약 실행은 몇 시간씩 늦거나 빠진다. 정한 시각을 넘겼으면 열려 있는 화면이 대신 부탁한다. 시각마다 한 번뿐이다. */
async function catchUp() {
  const { run } = data.status, slot = missed();
  if (!run || !slot || slot === tried || collecting()) return;
  tried = slot;
  try {
    const r = await fetch(`https://api.github.com/repos/${run.repo}/actions/workflows/publish.yml/runs?per_page=1`, {
      cache: 'no-store', headers: { Authorization: `Bearer ${run.token}`, Accept: 'application/vnd.github+json' }, signal: AbortSignal.timeout(5000) });
    if (!r.ok) return;
    const [newest] = (await r.json()).workflow_runs;
    if (newest && Date.parse(newest.created_at) + 9 * 36e5 >= slot - 600000) {  // 동료의 화면이나 예약이 먼저 시작했다. 실패했어도 되풀이하지 않는다
      if (newest.status !== 'completed') asked = { at: Date.now(), last: data.status.last };
      return;
    }
    await collect();
  } catch {}  // 스스로 하는 일이라 안 되면 조용히 둔다. 단추를 누르면 까닭이 나온다
}

let fresh = null;
const sync = () => (fresh ??= load().then(() => Promise.all([pull(), pullNotes()])).finally(() => { fresh = null; }));  // 목록과 상태를 함께 물어도 한 번만 읽는다

export async function ask(path, body) {
  const [what, query] = path.split('?');
  if (what === '/api/status' || what === '/api/items' || !data) await sync();
  if (what === '/api/collect') return collect();
  if (what === '/api/items') return board(Number(new URLSearchParams(query).get('company')));
  if (what === '/api/mark') return mark(body);
  if (what === '/api/body') {
    const all = await far('bodies.json'), item = shown.find(i => i.id === body.id);
    return { text: item && urls(item).map(url => all[url]).find(Boolean) || '' };
  }
  if (what === '/api/company') return save(body);
  if (what === '/api/company/delete') return drop(body);
  await catchUp();
  return { ...data.status, run: !!data.status.run, marks: !!data.status.marks, together, unread, companies: companies(), collecting: collecting(), untouched: !localStorage.getItem('companies'),
    choices: { region: Object.keys(data.rules.regions), trades: Object.keys(data.rules.trades), also: data.rules.also } };
}
