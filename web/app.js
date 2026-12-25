const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const el = (tag, props = {}, ...kids) => {
  const { data, ...rest } = props;
  const node = Object.assign(document.createElement(tag), rest);
  Object.assign(node.dataset, data);
  node.append(...kids.filter(k => k !== null && k !== undefined));
  return node;
};

const KINDS = { invest: '투자사 모집', gov: '지원사업', event: '행사', news: '소식' };
const PILLS = { all: '전체', match: '낱말 맞음', soon: '7일 안', invest: '모집', gov: '지원사업', event: '행사' };
const WHO = { panda: '노랑이', axl: '초록이' };  // 표시를 함께 쓰는 화면에서 누가 남겼는지 가르는 캐릭터
const TABS = { date: '마감 있음', quick: '빨리 신청', always: '언제나 신청', unknown: '마감 확인 필요', news: '소식', job: '고용', mine: '선택함', out: '제외함' };

// 사람을 뽑거나 붙잡아 둘 때 받는 지원. 교육뿐인 '인력양성'과 창업 지원인 '중장년'은 넣지 않는다
const HIRE = /고용|일자리|채용|인건비|인턴|일\s*경험|현장실습|신중년|(?:연구|대체|기능|외국|외국전문)인력|육아휴직|출산휴가|워라밸|일학습|뉴딜\s*아카데미|경력단절|경력보유|새일|병역|전문연구요원|산업기능요원|내일채움|이음공제|사회보험료/;

let items = [];
let status = { sources: [], links: [], companies: [] };
let now = '';
let me = localStorage.getItem('me');  // 내가 고른 캐릭터
let company = Number(localStorage.getItem('company')) || 0;  // 보고 있는 회사. 이 화면에서만 기억한다
let filter = 'all';
let tab = 'date';
let showFolded = false;
let outByDue = false;  // 제외함: 제외한 순서로 보다가 '남은 날'을 누르면 마감 순서로 본다
let openId = null;
const listeners = [];
const shared = window.SNAPSHOT;  // 동료가 보는 화면에만 들어 있다
const web = 'web' in document.body.dataset ? await import('./local.js') : null;  // 인터넷에 올린 화면에서는 서버 대신 답한다

// ── 계산 ────────────────────────────────────────────
const dayNumber = iso => Date.parse(iso.slice(0, 10) + 'T00:00Z') / 864e5;
const daysLeft = i => (i.due_type === 'date' ? dayNumber(i.due) - dayNumber(now) : null);
const daysText = i => {
  const d = daysLeft(i);
  if (d === null) return { quick: '빨리', always: '상시', unknown: '확인', none: i.kind === 'invest' ? '대기' : '소식' }[i.due_type];
  return i.ended ? '마감' : d === 0 ? '오늘' : `${d}일`;
};
const isSoon = i => i.due_type === 'date' && !i.ended && daysLeft(i) <= 7;
const tone = i => (i.ended ? 'news' : isSoon(i) ? 'soon' : i.kind);
const dateText = iso => {
  const [, y, m, d, h, min] = iso.match(/(\d+)-(\d+)-(\d+)(?:T(\d+):(\d+))?/);
  const year = y === now.slice(0, 4) ? '' : `${y}년 `;
  return `${year}${+m}월 ${+d}일${h ? ` ${+h}시${+min ? ` ${+min}분` : ''}` : ''}`;
};
const dueText = i => ({
  date: () => dateText(i.due), quick: () => '예산이나 인원이 차면 끝남', always: () => '상시 접수',
  unknown: () => '원문에서 확인', none: () => (i.kind === 'invest' ? '일정 나오지 않음' : '마감 없음'),
}[i.due_type]());
const notYet = i => i.due_type === 'date' && i.start && i.start > (i.start.includes('T') ? now : now.slice(0, 10));
const foldWhy = i => (i.hidden || mine(i) ? '' : i.fold);  // 제외한 공고는 접지 않고 '제외함'에만 둔다
const listed = i => !i.hidden && !foldWhy(i);
const tabOf = i => (i.due_type === 'none' ? (i.kind === 'invest' ? 'always' : 'news') : i.due_type);
const fits = i => filter === 'all' || (filter === 'soon' ? isSoon(i) : filter === 'match' ? i.words.length > 0 : i.kind === filter);
const byDue = (a, b) => (a.due < b.due ? -1 : a.due > b.due ? 1 : a.id - b.id);
const byNew = (a, b) => ((b.posted || b.first_seen) > (a.posted || a.first_seen) ? 1 : -1);

const flags = (kind = filter) => {
  const keep = filter;
  filter = kind;
  const out = items.filter(i => i.due_type === 'date' && !i.ended && !i.applied && listed(i) && fits(i)).sort(byDue);
  filter = keep;
  return out;
};

// ── 서버와 주고받기 ─────────────────────────────────────
async function ask(path, body) {
  if (web) return web.ask(path, body);
  const r = await fetch(path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .catch(() => { throw new Error('사이트가 꺼져 있음. 실행.bat을 다시 열고 이 화면을 새로 고쳐야 함'); });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  return data;
}

const current = () => status.companies.find(c => c.id === company);

let loaded = { at: 0, day: '' };
function loadShared() {
  // 화면을 열어 둔 채 날이 바뀌어도 남은 날은 오늘을 기준으로 센다
  now = new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 16);
  ({ status, company } = shared);
  items = shared.items.filter(i => i.due_type !== 'date' || i.due >= (i.due.includes('T') ? now : now.slice(0, 10)));
  for (const i of items) i.new = i.new && i.first_seen.slice(0, 10) === now.slice(0, 10);
  loaded = { at: Date.now(), day: new Date().toDateString() };
  draw();
}

async function load() {
  if (shared) return loadShared();
  const asked = company;
  const [a, b] = await Promise.all([ask(`/api/items?company=${asked}`), ask('/api/status')]);
  if (asked !== company) return;  // 기다리는 사이 다른 회사를 골랐다
  ({ items, now, company } = a);
  status = b;
  if (filter === 'match' && !current()?.words) filter = 'all';
  loaded = { at: Date.now(), day: new Date().toDateString() };
  draw();
}

let timer;
let version;
async function renew() {
  if (web) {  // GitHub는 화면 파일을 10분 동안 옛것으로 준다. 이 화면이 쓰는 파일을 새로 받아 둔 뒤에 다시 연다
    const mine = performance.getEntriesByType('resource').map(r => r.name).filter(u => u.startsWith(location.origin) && !u.endsWith('data.bin'));
    await Promise.all([location.pathname, ...mine].map(u => fetch(u, { cache: 'reload' }).catch(() => {})));
    localStorage.setItem('version', status.version);
  }
  location.reload();
}
let finished = 0;  // 수집이 방금 끝난 때. 1분 동안 '완료'라고 알린다
async function watch() {
  clearTimeout(timer);
  if (shared) {
    if (loaded.day !== new Date().toDateString()) return location.reload();
    timer = setTimeout(watch, 600000);
    return;
  }
  try {
    const was = status.collecting;
    const before = status.last;
    status = await ask('/api/status');
    // 화면 파일이 바뀌면 스스로 새로 연다. 웹에서는 지난번에 본 것과 견줘, 방금 연 화면이 옛 파일이어도 알아챈다
    const known = web ? localStorage.getItem('version') : version;
    if (known && status.version !== known && !$('dialog[open], :popover-open')) return renew();
    if (web && !known) localStorage.setItem('version', status.version);
    version = version || status.version;
    if (was && !status.collecting && status.last !== before) {
      finished = Date.now();
      setTimeout(drawHeader, 61000);
    }
    // 날이 바뀌거나 마감 시각이 지나면 남은 날도 달라지므로 새 공고가 없어도 다시 읽는다
    const old = Date.now() - loaded.at > (status.marks ? 110000 : 300000) ||  // 함께 쓰는 표시는 2분마다 다시 읽는다
      loaded.day !== new Date().toDateString();
    if (old || status.last !== before || was !== status.collecting) await load();
    drawHeader();
  } catch {
    $('#collected').textContent = web ? '공고를 읽지 못함. 잠시 뒤 다시 열어 볼 것' : '연결이 끊김. 실행.bat을 다시 열어야 함';
  }
  timer = setTimeout(watch, status.collecting ? (web ? 20000 : 1500) : web ? (status.marks ? 120000 : 600000) : 30000);
}

async function collectNow() {
  status.collecting = true;
  drawHeader();
  try {
    const { started } = await ask('/api/collect', {});
    if (!started) {
      status.collecting = false;
      drawHeader();
      $('#collected').textContent = `${current()?.name}, 10분 안에 모은 공고에서 골랐음`;
      clearTimeout(timer);
      timer = setTimeout(watch, 4000);
      return;
    }
  } catch (e) {
    if (web) {  // PC에서는 아래 watch가 상태를 알려 준다
      status.collecting = false;
      drawHeader();
      $('#collected').textContent = e.message;
      return;
    }
  }
  clearTimeout(timer);
  timer = setTimeout(watch, web ? 20000 : 1000);
}

async function saveMark(id, fields, who = company) {
  const i = items.find(x => x.id === id);
  if (i) {  // 저장을 기다리지 않고 화면부터 바꾼다. 저장하지 못하면 아래 load가 되돌린다
    Object.assign(i, fields);
    if (me) i.by = { ...i.by, ...Object.fromEntries(Object.keys(fields).map(k => [k, me])) };
    draw();
  }
  try {
    await ask('/api/mark', { id, company: who, ...signed(), ...fields });
  } finally {
    await load().catch(() => {});
  }
}

// ── 그리기 ───────────────────────────────────────────
const signed = () => (me ? { by: me } : {});
const by = (i, k) => (i[k] && i.by?.[k] ? ` by-${i.by[k]}` : '');
const icon = name => {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.append(document.createElementNS('http://www.w3.org/2000/svg', 'use'));
  svg.firstChild.setAttribute('href', `#i-${name}`);
  return svg;
};

function drawHeader() {
  const failed = status.sources.filter(s => s.ok === false && s.error !== '인증키 필요').length;
  const last = status.last && (status.last.slice(0, 10) === now.slice(0, 10) ? status.last.slice(11) : dateText(status.last));
  const name = current() ? `${current().name}, ` : '';
  const fresh = !status.collecting && Date.now() - finished < 60000;
  $('#collected').textContent = name + (fresh ? '수집 완료. ' : '') + (status.collecting ? (web ? '공고를 모으는 중. 3~4분 걸림' : '공고를 모으는 중') : last ? `${last}에 수집함${failed ? `, ${failed}곳 실패` : ''}` : '아직 모은 적 없음');
  $('#collect').textContent = web ? (status.untouched ? '내 조건 정하기' : '내 조건') : status.collecting ? '수집 중' : fresh ? '완료' : '지금 수집';
  $('#collect').classList.toggle('busy', !web && !!status.collecting);
  $('.here-only').textContent = !status.marks ? '조건과 표시는 이 브라우저에만 저장됨. 다른 기기에서는 따로 정해야 함'
    : status.together === 'on' ? '표시와 회사 조건을 초대받은 사람과 함께 씀' : `표시를 함께 쓰지 못하는 중: ${status.together}`;
  Object.assign($('#companies .who'), { hidden: !status.marks, textContent: `내 캐릭터: ${WHO[me] || '고르지 않음'}` });
  for (const b of $$('.again')) Object.assign(b, { hidden: !(web && status.run), disabled: !!status.collecting, textContent: status.collecting ? '수집 중' : fresh ? '완료' : '지금 수집' }).classList.toggle('busy', !!status.collecting);
}

function drawPills() {
  for (const box of $$('[data-kinds]')) {
    const onHike = !!box.closest('#hike');
    const pool = onHike ? null : items.filter(i => !foldWhy(i) && inTab(i));
    box.replaceChildren(...Object.entries(PILLS).filter(([k]) => k !== 'match' || current()?.words).map(([k, name]) => {
      const keep = filter;
      filter = k;
      const n = onHike ? flags(k).length : pool.filter(fits).length;
      filter = keep;
      const b = el('button', { type: 'button', onclick: () => setFilter(k) }, k === 'all' ? null : el('span', { className: `dot ${k}` }), `${name} ${n}`);
      b.setAttribute('aria-pressed', filter === k);
      return b;
    }));
  }
}

const mine = i => !!(i.star || i.applied || i.memo || i.my_due);
const inTab = i => (tab === 'out' ? !!i.hidden : !i.hidden && (tab === 'mine' ? mine(i) : !i.ended && (tab === 'job' ? tabOf(i) !== 'news' && HIRE.test(i.title) : tabOf(i) === tab)));

function chips(i) {
  const out = [];
  if (i.hidden && i.by?.hidden) out.push(el('span', { className: `chip${by(i, 'hidden')}` }, WHO[i.by.hidden]));  // 누가 뺐는지가 언제나 맨 앞
  if (i.new) out.push(el('span', { className: 'chip' }, '새로 옴'));
  if (i.prev_due && !i.ended) out.push(el('span', { className: 'chip warn' }, '마감 바뀜'));
  if (notYet(i)) out.push(el('span', { className: 'chip check' }, '접수 전'));
  if (i.star) out.push(el('span', { className: `chip star-on${by(i, 'star')}` }, '관심'));
  if (i.memo && status.marks) out.push(el('span', { className: `chip memo${by(i, 'memo')}` }, i.memo.length > 16 ? `${i.memo.slice(0, 16)}…` : i.memo));
  if (i.applied) out.push(el('span', { className: 'chip applied' }, '지원함'));
  if (i.words.length) out.push(el('span', { className: 'chip match' }, i.words.join(', ')));
  if (foldWhy(i)) out.push(el('span', { className: 'chip' }, foldWhy(i)));
  return out;
}

function row(i) {
  const noTime = i.due_type === 'date' && !i.due.includes('T') && !i.ended;
  const button = el('button', { type: 'button', className: 'open' }, i.title);
  const out = el('button', { type: 'button', className: 'out' }, i.ended ? '삭제하기' : i.hidden ? '되돌리기' : '제외');
  out.setAttribute('aria-label', `${i.title} ${out.textContent}`);
  out.onclick = e => {
    e.stopPropagation();
    if (!i.ended) return exclude(i, i.hidden ? 0 : 1, out.closest('tr'));
    // 마감된 공고는 표시가 있어서 남아 있는 것이다. 표시를 모두 풀면 목록에서 빠진다
    if (confirm(`마감된 공고를 삭제함. 관심, 지원함, 메모도 함께 지워지고 되돌릴 수 없음.\n\n${i.title}`)) saveMark(i.id, { star: 0, applied: 0, hidden: 0, memo: '', my_due: '' });
  };
  return el('tr', { onclick: () => select(i.id) },
    el('td', { className: isSoon(i) ? 'soon' : '' }, daysText(i)),
    el('td', {}, el('span', { className: `dot ${i.kind}` }), KINDS[i.kind]),
    el('td', {}, i.org), el('td', {}, button),
    el('td', {}, dueText(i), noTime ? el('small', {}, '시각은 원문 확인') : null,
      i.due_type !== 'date' && i.posted ? el('small', {}, `${dateText(i.posted)} 게시`) : null),
    el('td', {}, ...chips(i)),
    el('td', {}, out));
}

let undoTimer;
function say(text, button) {
  $('#undo').replaceChildren(el('span', {}, text), ...(button ? [button] : []));
  $('#undo').showPopover();
  clearTimeout(undoTimer);
  undoTimer = setTimeout(() => $('#undo').hidePopover(), 8000);
}

async function exclude(i, on, from) {
  const at = $$('#rows tr').indexOf(from);
  const who = company;
  on = on ? Date.now() : 0;  // 제외한 때를 값으로 남겨 제외함에서 그 순서로 보여 준다
  i = items.find(x => x.id === i.id) || i;  // 되돌리기를 누르기 전에 목록을 새로 읽었을 수 있다
  i.hidden = on;  // 여러 건을 잇달아 제외할 수 있게 저장을 기다리지 않고 바로 뺀다
  if (me) i.by = { ...i.by, hidden: me };
  draw();
  const left = $$('#rows .out');
  if (at >= 0) left[Math.min(at, left.length - 1)]?.focus({ preventScroll: true });
  say(`${on ? '제외함' : '되돌림'}: ${i.title}`, el('button', { type: 'button', onclick: () => exclude(i, on ? 0 : 1) }, on ? '되돌리기' : '다시 제외'));
  try {
    await ask('/api/mark', { id: i.id, company: who, ...signed(), hidden: on });
  } catch (e) {
    say(`저장하지 못함: ${e.message}`);
    await load().catch(() => {});
  }
}

function drawList() {
  const all = items.filter(i => !foldWhy(i));
  const fresh = all.filter(i => !i.hidden);
  const soon = fresh.filter(i => isSoon(i) && !i.applied).length;
  $('#summary').textContent = `7일 안 마감 ${soon}건, 오늘 새로 온 공고 ${fresh.filter(i => i.new).length}건`;
  const keep = tab;
  $('.tabs').replaceChildren(...Object.entries(TABS).filter(([k]) => !shared || (k !== 'mine' && k !== 'out')).map(([k, name]) => {
    tab = k;
    const b = el('button', { type: 'button', role: 'tab', onclick: () => { tab = k; showFolded = false; draw(); } }, `${name} ${all.filter(inTab).length}`);
    b.setAttribute('aria-selected', k === keep);
    return b;
  }));
  tab = keep;
  const q = $('#q').value.trim().toLowerCase();
  const dueFirst = (a, b) => (a.due || '9').localeCompare(b.due || '9');
  const order = tab === 'date' ? byDue : tab === 'mine' || (tab === 'out' && outByDue) ? dueFirst : tab === 'job' ? (a, b) => dueFirst(a, b) || byNew(a, b) : tab === 'out' ? (a, b) => b.hidden - a.hidden || byNew(a, b) : byNew;
  $('#list th').replaceChildren(tab === 'out' ? el('button', { type: 'button', className: 'sort', title: outByDue ? '제외한 순서로 보기' : '마감 순서로 보기', onclick: () => { outByDue = !outByDue; draw(); } }, outByDue ? '남은 날 ▲' : '남은 날 (제외한 순서)') : '남은 날');
  const found = items.filter(i => inTab(i) && fits(i) && `${i.title} ${i.org}`.toLowerCase().includes(q)).sort(order);
  const shown = found.filter(i => !foldWhy(i));
  const folded = found.filter(foldWhy);
  $('#rows').replaceChildren(...[...shown, ...(showFolded ? folded : [])].map(row));
  $('#none').hidden = shown.length > 0;
  $('#none').textContent = q ? '찾는 공고가 없음. 다른 낱말이나 다른 마감 방식에서 찾아볼 것' : '여기에 해당하는 공고가 없음';
  $('#folded').hidden = !folded.length;
  $('#folded').textContent = showFolded ? `접힌 공고 ${folded.length}건 숨기기` : `접힌 공고 ${folded.length}건 보기`;
  $('#folded').setAttribute('aria-expanded', showFolded);
}

// ── AI 요약 ──────────────────────────────────────────
const BRIEF = { who: '신청자격', area: '지역조건', gives: '받는 것', pays: '회사부담(비용)' };
const LONG = { ...BRIEF, until: '마감일', team: '신청 방식', caution: '주의할 점' };
const PICKS = { all: ['전체', () => true], soon: ['7일 안', isSoon], free: ['부담 없음', i => i.brief.pays.kind === '없음'], alone: ['혼자 가능', i => i.brief.team.kind === '혼자 가능'] };
let pick = 'all';
const opened = new Set();  // 펼쳐 둔 칸. 2분마다 다시 그려도 닫히지 않게 기억한다
const bodies = new Map();  // 받아 둔 공고 본문

const fact = (name, text, quotes = []) => [el('dt', {}, name), el('dd', {}, text, ...quotes.map(q => el('q', {}, q)))];
const briefDue = i => {
  const n = i.brief, exact = i.due_type === 'date' && !i.due.includes('T') && n.due === i.due && n.due_time;
  return dueText(exact ? { ...i, due: `${i.due}T${n.due_time.padStart(5, '0')}` } : i) + (n.due_differs && n.due === i.due ? ' (공고 본문과 다름, 원문 확인)' : '');
};

/** 짧은 브리핑과 펼쳐 보는 긴 설명. 요약 화면과 자세히 창이 함께 쓴다. */
function briefOf(i) {
  const n = i.brief;
  return [el('p', { className: 'line' }, n.line),
    el('dl', {}, ...Object.entries(BRIEF).flatMap(([k, name]) => fact(name, n.short[k])), ...fact('마감일', briefDue(i))),
    fold(i, 'more', '자세히 보기', box => box.append(el('dl', {},
      ...Object.entries(LONG).flatMap(([k, name]) => fact(name, [n[k].kind, n[k].text].filter(Boolean).join(', '), n[k].quotes)),
      ...n.watch.flatMap(w => fact('놓치기 쉬운 것', w.text, w.quotes)),
      ...fact('제출 서류', n.papers.join(', ') || '공고 본문에 없음'), ...fact('신청 방법', n.how), ...fact('문의처', n.contact))))];
}

const bodyOf = i => fold(i, 'body', '공고 본문 보기', async box => {
  const p = box.appendChild(el('p', { className: 'body' }, bodies.get(i.url) ?? '불러오는 중'));
  if (bodies.has(i.url)) return;
  try {
    const { text } = await ask('/api/body', { id: i.id });
    if (text) bodies.set(i.url, text);
    p.textContent = text || '저장된 본문이 없음. 제목을 눌러 원문을 볼 것';
  } catch (e) {
    p.textContent = `본문을 읽지 못함: ${e.message}`;
  }
});

function fold(i, what, name, fill) {
  const key = `${what} ${i.url}`, box = el('details', { className: what }, el('summary', {}, name));
  box.ontoggle = () => {
    box.open ? opened.add(key) : opened.delete(key);
    if (box.open && box.children.length === 1) fill(box);
  };
  if (opened.has(key)) { box.open = true; fill(box); }  // 다시 그릴 때 높이가 흔들리지 않게 바로 채운다
  return box;
}

const PICTURE = '그림 공고라 요약하지 못함. 제목을 눌러 직접 확인할 것.';

function briefCard(i) {
  const button = (name, run) => {
    const b = el('button', { type: 'button', className: 'btn line', onclick: () => {
      const at = $$('#brief article').indexOf(b.closest('article'));
      run();
      const left = $$('#brief article');
      left[Math.min(at, left.length - 1)]?.querySelector('button')?.focus({ preventScroll: true });
    } }, name);
    b.setAttribute('aria-label', `${i.title} ${name}`);
    return b;
  };
  return el('article', {},
    el('p', { className: 'card-top' }, el('span', { className: `days ${tone(i)}` }, daysText(i)), el('span', {}, i.org), ...chips(i)),
    el('h2', {}, el('a', { href: i.url, target: '_blank', rel: 'noopener noreferrer' }, i.title)),
    ...(i.brief ? briefOf(i) : [el('p', { className: 'line' }, `${i.picture ? PICTURE : '요약 없음, 원문 확인.'} 마감 ${dueText(i)}`)]),
    el('footer', {}, i.brief ? bodyOf(i) : null, el('div', { className: 'row' }, button('관심', () => like(i, 1)), button('제외', () => exclude(i, 1)))));
}

async function like(i, on) {
  say(`${on ? '선택함으로 옮김' : '되돌림'}: ${i.title}`, el('button', { type: 'button', onclick: () => like(i, on ? 0 : 1) }, on ? '되돌리기' : '다시 관심'));
  await saveMark(i.id, { star: on }).catch(e => say(`저장하지 못함: ${e.message}`));
}

/** 아직 정하지 않은 공고만 마감이 가까운 순서로 보여 준다. 지역이 안 맞는 것과 요약이 없는 것은 맨 아래에 한 줄로 접는다. */
function drawBriefs() {
  if (document.body.dataset.view !== 'brief') return;
  const open = items.filter(i => i.due_type === 'date' && !i.ended && listed(i) && !mine(i)).sort(byDue);
  const ready = open.filter(i => i.brief && !i.away), shown = ready.filter(PICKS[pick][1]);
  $('#brief-count').textContent = `정할 공고 ${ready.length}건`;
  $('#brief .pills').replaceChildren(...Object.entries(PICKS).map(([k, [name, test]]) => {
    const b = el('button', { type: 'button', onclick: () => { pick = k; drawBriefs(); } }, `${name} ${ready.filter(test).length}`);
    b.setAttribute('aria-pressed', pick === k);
    return b;
  }));
  $('#briefs').replaceChildren(...shown.map(briefCard));
  $('#brief .none').hidden = shown.length > 0;
  $('#brief .none').textContent = status.unread || (ready.length ? '여기에 해당하는 공고가 없음' : '정할 공고가 없음. 새 공고는 수집한 뒤 저절로 요약됨');
  $('#brief .later').replaceChildren(...[['away', '지역 안 맞음', open.filter(i => i.away)], ['picture', '그림 공고, 직접 확인', open.filter(i => i.picture)],
    ['bare', '요약 없는 공고', open.filter(i => !i.brief && !i.picture)]]
    .filter(([, , list]) => list.length).map(([k, name, list]) => fold({ url: '' }, k, `${name} ${list.length}건`, box => box.append(...list.map(briefCard)))));
}

function drawSources() {
  $('#source-rows').replaceChildren(...status.sources.map(s => el('tr', {},
    el('td', {}, el('a', { href: s.home, target: '_blank', rel: 'noopener noreferrer' }, s.name)),
    el('td', {}, s.ok ? '정상' : el('span', { className: `chip ${s.error === '인증키 필요' ? 'check' : 'warn'}` }, s.ok === null ? '아직 모으지 않음' : s.error)),
    el('td', {}, s.last_ok ? `${dateText(s.last_ok.slice(0, 10))} ${s.last_ok.slice(11)}` : '없음'),
    el('td', {}, s.last_ok ? `${s.last_count}건` : ''))));
  $('#links').replaceChildren(...status.links.map(l => el('li', {}, el('a', { href: l.url, target: '_blank', rel: 'noopener noreferrer' }, l.name), el('span', {}, l.why))));
}

function drawShare() {
  const on = status.office;
  $('#share dl').replaceChildren(...[['상태', on ? '켜짐' : '꺼짐'], ['주소', on]].filter(f => f[1]).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v)]));
  $('#share .open').textContent = on ? '사내에서 보기 끄기' : '사내에서 보기 켜기';
  $('#share .copy').hidden = !on;
}

function shareNote(text, bad) {
  $('#share .saved').className = bad ? 'saved bad' : 'saved';
  $('#share .saved').textContent = text;
}

const fillTop = (root, i) => {
  $('.days', root).textContent = daysText(i);
  $('.days', root).className = `days ${tone(i)}`;
  $('.org', root).textContent = i.org;
  $('h2', root).textContent = i.title;
  $('a.btn', root).href = i.url;
};

function drawDetail() {
  const i = items.find(x => x.id === openId);
  const d = $('#detail');
  if (!i) return d.open && d.close();
  fillTop(d, i);
  $('.changed', d).hidden = !i.prev_due;
  if (i.prev_due) $('.changed', d).textContent = `마감이 ${dateText(i.prev_due)}에서 바뀜`;
  const facts = [['마감', dueText(i) + (i.due_type === 'date' && !i.due.includes('T') ? ' (시각은 원문 확인)' : '')],
    ['접수 시작', i.start && dateText(i.start)], ['종류', KINDS[i.kind]], ['대상', i.target], ['지역', i.region], ['게시일', i.posted && dateText(i.posted)],
    ['출처', status.sources.find(s => s.id === i.source)?.name]];
  $('dl', d).replaceChildren(...facts.filter(f => f[1]).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v)]));
  $('.text', d).textContent = i.brief ? '' : i.summary || '';
  $('.brief', d).replaceChildren(...(i.brief ? [el('p', { className: 'lead' }, 'AI 요약. 신청하기 전에 원문을 확인할 것'), ...briefOf(i)] : i.picture ? [el('p', { className: 'lead' }, '그림 공고라 요약하지 못함. 원문을 직접 확인할 것')] : []));
  $('.also', d).replaceChildren(...(i.also.length ? ['다른 곳에도 올라옴:', ...i.also.map(a => el('a', { href: a.url, target: '_blank', rel: 'noopener noreferrer' }, a.org))] : []));
  for (const b of $$('[data-mark]', d)) {
    b.setAttribute('aria-pressed', !!i[b.dataset.mark]);
    b.className = `btn line${by(i, b.dataset.mark)}`;
  }
  $('[data-field=memo]', d).className = by(i, 'memo').trim();
  for (const f of $$('[data-field]', d)) if (f !== document.activeElement) f.value = i[f.dataset.field].slice(0, f.type === 'date' ? 10 : undefined);
}

function draw() {
  drawHeader();
  drawPills();
  drawList();
  drawSources();
  if (!shared && !web) drawShare();
  drawBriefs();
  if ($('#detail').open) drawDetail();
  listeners.forEach(f => f());
}

// ── 조작 ────────────────────────────────────────────
function setFilter(k) {
  filter = k;
  draw();
}

function select(id) {
  openId = id;
  $('#detail .saved').textContent = '';
  $('#detail').showModal();
  drawDetail();
}

async function saveField(fields, id = openId, who = company) {
  const note = $('#detail .saved');
  try {
    await saveMark(id, fields, who);
    note.className = 'saved';
    note.textContent = '저장함';
  } catch (e) {
    note.className = 'saved bad';
    note.textContent = `저장하지 못함: ${e.message}`;
  }
}

// ── 회사 ────────────────────────────────────────────
function drawCompanies() {
  $('#companies ul').replaceChildren(...status.companies.map(c => {
    const pick = el('button', { className: 'btn line', onclick: () => chooseCompany(c.id) }, c.name);
    pick.setAttribute('aria-pressed', c.id === company);
    const edit = el('button', { className: 'round', onclick: () => editCompany(c) }, icon('edit'));
    edit.setAttribute('aria-label', `${c.name} 고치기`);
    return el('li', {}, pick, edit);
  }));
}

async function chooseCompany(id) {
  $('#companies').hidePopover();
  company = id;
  localStorage.setItem('company', id);
  await load();
  if (!web) await collectNow();
}

let editing = null;
function editCompany(c) {
  editing = c?.id ?? null;
  $('#companies').hidePopover();
  const box = $('#company'), form = $('form', box);
  $('h2', box).textContent = c ? `${c.name} 고치기` : '회사 추가';
  form.elements.region.replaceChildren(...['', ...status.choices.region].map(r => el('option', { value: r }, r || '정하지 않음')));
  for (const set of $$('[data-many]', box)) {
    const key = set.dataset.many;
    $('.picks', set).replaceChildren(...status.choices[key].map(x => el('label', {}, el('input', { type: 'checkbox', value: x, checked: !!c?.[key].includes(x) }), x)));
  }
  for (const key of ['name', 'region', 'founded', 'words', 'avoid']) form.elements[key].value = c?.[key] ?? '';
  const drop = $('.drop', box);
  drop.hidden = !c || status.companies.length < 2;
  drop.textContent = '회사 지우기';
  delete drop.dataset.sure;
  $('.saved', box).textContent = '';
  box.showModal();
}

async function sendCompany(path, body, next) {
  const note = $('#company .saved');
  try {
    const { id } = await ask(path, body);
    $('#company').close();
    await chooseCompany(next ?? id);
  } catch (e) {
    note.className = 'saved bad';
    note.textContent = `저장하지 못함: ${e.message}`;
  }
}

$('#companies').addEventListener('beforetoggle', drawCompanies);
$('#companies .who').onclick = () => { $('#companies').hidePopover(); $('#who').showModal(); };
for (const b of $$('#who [data-who]')) {
  b.onclick = () => {
    me = b.dataset.who;
    localStorage.setItem('me', me);
    $('#who').close();
    draw();
  };
}
$('#companies .add').onclick = () => editCompany(null);
$('#company .close').onclick = () => $('#company').close();
$('#company form').onsubmit = e => {
  e.preventDefault();
  const f = e.target.elements;
  const many = key => $$(`[data-many=${key}] :checked`).map(x => x.value);
  const body = { name: f.name.value, region: f.region.value, founded: f.founded.value, words: f.words.value, avoid: f.avoid.value, trades: many('trades'), also: many('also') };
  sendCompany('/api/company', editing === null ? body : { id: editing, ...body });
};
$('#company .drop').onclick = e => {
  if (!e.target.dataset.sure) {
    e.target.dataset.sure = 1;
    e.target.textContent = '정말 지우기. 관심과 메모도 지워짐';
    return;
  }
  sendCompany('/api/company/delete', { id: editing }, status.companies.find(c => c.id !== editing).id);
};

function route() {
  const view = { '#list': 'list', '#sources': 'sources', ...(web ? { '#brief': 'brief' } : shared ? {} : { '#share': 'share' }) }[location.hash] || 'hike';
  document.body.dataset.view = view;
  for (const a of $$('nav a')) a.toggleAttribute('aria-current', a.dataset.to === view);
  drawBriefs();
  scrollTo(0, 0);
  listeners.forEach(f => f());
}

$('#share .open').onclick = async () => {
  try {
    status.office = (await ask('/api/office', { on: !status.office, company })).office;
    shareNote(status.office ? '켰음. 주소를 복사해 동료에게 보내면 됨' : '껐음. 이제 이 PC에서만 열림');
    drawShare();
  } catch (e) {
    shareNote(e.message, true);
  }
};
$('#share .copy').onclick = () => navigator.clipboard.writeText(status.office)
  .then(() => shareNote('복사함. 동료가 브라우저 주소창에 붙여 넣으면 열림'), () => shareNote('복사하지 못함. 위 주소를 직접 골라 복사할 것', true));
$('#empty button').onclick = collectNow;
for (const b of $$('.again')) b.onclick = () => { $('#companies').hidePopover(); collectNow(); };
$('#q').oninput = drawList;
$('#folded').onclick = () => { showFolded = !showFolded; drawList(); };
$('#detail .close').onclick = () => $('#detail').close();
$('#detail').onclick = e => { if (e.target === $('#detail')) $('#detail').close(); };
for (const b of $$('#detail [data-mark]')) b.onclick = () => saveField({ [b.dataset.mark]: b.getAttribute('aria-pressed') === 'true' ? 0 : b.dataset.mark === 'hidden' ? Date.now() : 1 });  // 제외는 제외한 때를 남긴다
// 날짜 칸은 숫자 하나마다 바뀌었다고 알리므로, 다 적고 잠깐 쉬었을 때 저장한다
for (const f of $$('#detail [data-field]')) {
  f.oninput = () => {
    clearTimeout(f.wait);
    if (f.type === 'date' && f.value && f.value < '2020') return;  // 연도를 적는 중
    const id = openId, who = company, value = f.value;
    f.wait = setTimeout(() => saveField({ [f.dataset.field]: value }, id, who), 800);
  };
}
addEventListener('hashchange', route);

window.board = {
  flags, select, saveMark, exclude, fillTop, tone, daysText, daysLeft, dueText, icon, by,
  get me() { return me; },
  get items() { return items; }, get company() { return company; }, get filter() { return filter; },
  count: k => items.filter(i => listed(i) && !i.ended && tabOf(i) === k).length,
  openTab(k) { tab = k; filter = 'all'; location.hash = '#list'; draw(); },
  onChange: f => listeners.push(f),
};

document.body.classList.toggle('shared', !!shared);
document.body.classList.toggle('web', !!web);
route();
if (web) await web.enter($('#invite'));
await load().catch(e => { $('#collected').textContent = `공고를 열지 못함: ${e.message}`; });  // 까닭이 안 보이면 빈 화면만 남는다
if (status.marks && !me) $('#who').showModal();  // 함께 쓰는 화면에서는 누구인지부터 고른다
watch();
import('./hike.js').catch(error => {
  console.error(error);  // 3D를 켜지 못하는 PC에서는 목록을 바로 보여 준다
  $('nav a[data-to=hike]').hidden = true;
  if (document.body.dataset.view === 'hike') location.hash = '#list';
});
