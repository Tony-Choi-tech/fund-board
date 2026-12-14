// 하이킹 첫 화면. 공고 하나가 깃발 하나이고, 판다가 마감이 가까운 깃발부터 걸어간다.
import * as T from './vendor/three.module.js';

const board = window.board;
const $ = s => document.querySelector(s);
const box = $('#scene');
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const COLORS = { soon: '#cf3f0c', invest: '#0f7a4b', gov: '#ffc21a', event: '#2762d6', news: '#8ea39a' };
const GAP = 8.5;      // 깃발 사이 거리
const START = 11;     // 출발점에서 첫 깃발까지
const WIDE = 150;     // 땅의 너비
const FRONT = 34;     // 땅이 시작하는 앞쪽 끝. 카메라보다 뒤에 있어야 한다
const SHOW = 130;     // 이보다 먼 나무와 깃발은 그리지 않는다

const renderer = new T.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
box.append(renderer.domElement);
const fade = Object.assign(document.createElement('div'), { id: 'fade' });
box.append(fade);

const scene = new T.Scene();
scene.fog = new T.Fog('#c4e4f2', 45, 165);
scene.background = (() => {
  const c = Object.assign(document.createElement('canvas'), { width: 2, height: 256 });
  const g = c.getContext('2d');
  const fill = g.createLinearGradient(0, 0, 0, 256);
  fill.addColorStop(0, '#86c8ec');
  fill.addColorStop(0.45, '#c4e4f2');
  g.fillStyle = fill;
  g.fillRect(0, 0, 2, 256);
  const t = new T.CanvasTexture(c);
  t.colorSpace = T.SRGBColorSpace;
  return t;
})();
const camera = new T.PerspectiveCamera(38, 1, 0.5, 260);
scene.add(new T.HemisphereLight('#e4f4ff', '#7fae55', 2.1));
const sun = new T.DirectionalLight('#fff1d6', 2.6);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, { left: -34, right: 34, top: 44, bottom: -30, near: 1, far: 130 });
sun.shadow.bias = -0.0006;
sun.shadow.normalBias = 0.06;
scene.add(sun, sun.target);

// ── 땅과 길 ───────────────────────────────────────────
const roll = seed => () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
const pathX = z => Math.sin(z * 0.085) * 8.5 + Math.sin(z * 0.031) * 4;
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
function ground(x, z) {
  const off = Math.abs(x - pathX(z));
  const hills = Math.sin(x * 0.11 + z * 0.05) * 1.5 + Math.sin(x * 0.05 - z * 0.09 + 2) * 1.9 + Math.sin(z * 0.17 + x * 0.02) * 0.6;
  const rim = smooth(26, 70, Math.abs(x)) * 7;
  return -z * 0.13 + hills * smooth(1.6, 15, off) + rim + Math.sin(z * 0.07) * 0.9;
}

const sideAt = z => new T.Vector3(1, 0, -(pathX(z + 0.1) - pathX(z - 0.1)) / 0.2).normalize();

let track = [];  // 길을 따라간 거리로 자리를 찾기 위한 표
function layTrack(length) {
  track = [{ s: 0, z: 8 }];
  while (track.at(-1).s < length) {
    const { s, z } = track.at(-1);
    track.push({ s: s + Math.hypot(0.25, pathX(z) - pathX(z - 0.25)), z: z - 0.25 });
  }
}
function at(s) {
  let lo = 0, hi = track.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (track[mid].s > s) hi = mid; else lo = mid; }
  const a = track[lo], b = track[hi];
  const t = Math.min(1, Math.max(0, (s - a.s) / (b.s - a.s || 1)));
  const z = a.z + (b.z - a.z) * t;
  return { x: pathX(z), z, side: sideAt(z) };
}

const stuff = color => new T.MeshStandardMaterial({ color, roughness: 0.85 });
const painted = new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 });

// 색칠한 여러 모양을 하나로 합친다. 나무 한 종류가 그리기 한 번으로 끝난다.
function merge(parts) {
  const pos = [], nor = [], col = [];
  for (const [shape, color, x, y, z, sx = 1, sy = sx, sz = sx] of parts) {
    const g = shape.toNonIndexed();
    g.applyMatrix4(new T.Matrix4().compose(new T.Vector3(x, y, z), new T.Quaternion(), new T.Vector3(sx, sy, sz)));
    const c = new T.Color(color);
    pos.push(...g.attributes.position.array);
    nor.push(...g.attributes.normal.array);
    for (let i = 0; i < g.attributes.position.count; i++) col.push(c.r, c.g, c.b);
  }
  const out = new T.BufferGeometry();
  out.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  out.setAttribute('normal', new T.Float32BufferAttribute(nor, 3));
  out.setAttribute('color', new T.Float32BufferAttribute(col, 3));
  return out;
}
const ball = new T.SphereGeometry(1, 14, 10);
const trunk = new T.CylinderGeometry(0.2, 0.28, 1, 8);
const cone = new T.ConeGeometry(1, 1, 12);
const TREES = [
  merge([[trunk, '#7a4a2c', 0, 0.9, 0, 1, 2, 1], [ball, '#5fae35', 0, 3.1, 0, 1.6, 1.5, 1.6], [ball, '#6fbe3f', 1, 2.5, 0.4, 1], [ball, '#54a02f', -1, 2.6, 0.2, 1.1], [ball, '#7cc94a', 0.1, 4, 0.1, 1.1]]),
  merge([[trunk, '#7a4a2c', 0, 0.7, 0, 1, 1.6, 1], [cone, '#2f8f4e', 0, 2.2, 0, 1.7, 2, 1.7], [cone, '#379b57', 0, 3.4, 0, 1.35, 1.8, 1.35], [cone, '#42a863', 0, 4.5, 0, 1, 1.7, 1]]),
  merge([[trunk, '#7a4a2c', 0, 0.8, 0, 1, 1.8, 1], [ball, '#3f9a45', 0, 2.8, 0, 1.5, 1.7, 1.5], [ball, '#4aa850', 0.8, 2.2, 0.5, 0.9]]),
];
const FLOWER = merge([[ball, '#ffffff', 0, 0.06, 0, 0.16, 0.05, 0.16]]);

let world = new T.Group();
let chunks = [];
scene.add(world);

function plant(length) {
  const rand = roll(20261211);
  const endZ = at(length).z;
  const depth = FRONT - endZ + 130;
  const plane = new T.PlaneGeometry(WIDE, depth, 96, Math.ceil(depth / 1.5)).rotateX(-Math.PI / 2).translate(0, 0, FRONT - depth / 2);
  const p = plane.attributes.position;
  const shade = [], a = new T.Color('#69b43a'), b = new T.Color('#8fd052'), c = new T.Color();
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i);
    p.setY(i, ground(x, z));
    c.lerpColors(a, b, 0.5 + 0.5 * Math.sin(x * 0.13 + Math.sin(z * 0.08) * 2));
    shade.push(c.r, c.g, c.b);
  }
  plane.setAttribute('color', new T.Float32BufferAttribute(shade, 3));
  plane.computeVertexNormals();
  const land = new T.Mesh(plane, painted);
  land.receiveShadow = true;
  world.add(land);

  // 길: 땅 위에 살짝 띄운 띠
  const pos = [], idx = [], across = [-1.35, -0.7, 0, 0.7, 1.35];
  for (let n = 0, z = FRONT; z > track.at(-1).z; n++, z -= 0.25) {
    const side = sideAt(z);
    across.forEach(w => { const x = pathX(z) + side.x * w, zz = z + side.z * w; pos.push(x, ground(x, zz) + 0.07, zz); });
    if (n) for (let k = 0; k < 4; k++) { const i = n * 5 + k; idx.push(i - 5, i - 4, i, i - 4, i + 1, i); }
  }
  const ribbon = new T.BufferGeometry();
  ribbon.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  ribbon.setIndex(idx);
  ribbon.computeVertexNormals();
  const road = new T.Mesh(ribbon, new T.MeshStandardMaterial({ color: '#e6d3a8', roughness: 1, side: T.DoubleSide }));
  road.receiveShadow = true;
  world.add(road);

  // 나무와 꽃: 앞뒤로 나눠 담아, 멀리 있는 것은 통째로 건너뛴다
  const m = new T.Matrix4(), q = new T.Quaternion(), up = new T.Vector3(0, 1, 0);
  const petals = ['#ffffff', '#ffd84d', '#f3a6c8', '#b7a5f5'].map(x => new T.Color(x));
  for (let z = 14; z > FRONT - depth + 10; z -= 30) {
    const spots = TREES.map(() => []);
    for (let n = 0; n < 46; n++) {
      const x = (rand() - 0.5) * (WIDE - 10), zz = z - rand() * 30;
      const off = Math.abs(x - pathX(zz));
      if (off < 6.5 || (off < 11 && rand() < 0.6) || (zz > -4 && Math.abs(x) < 20)) continue;
      spots[Math.floor(rand() * 3)].push([x, zz, 0.8 + rand() * 0.75, rand() * 6.3]);
    }
    const group = new T.Group();
    spots.forEach((list, kind) => {
      const trees = new T.InstancedMesh(TREES[kind], painted, list.length);
      list.forEach(([x, zz, size, turn], n) => trees.setMatrixAt(n, m.compose(new T.Vector3(x, ground(x, zz) - 0.15, zz), q.setFromAxisAngle(up, turn), new T.Vector3(size, size, size))));
      trees.castShadow = trees.receiveShadow = true;
      group.add(trees);
    });
    const flowers = new T.InstancedMesh(FLOWER, painted, 70);
    for (let n = 0; n < 70; n++) {
      const x = (rand() - 0.5) * 50, zz = z - rand() * 30;
      const on = Math.abs(x - pathX(zz)) > 2;
      flowers.setMatrixAt(n, m.compose(new T.Vector3(x, ground(x, zz), zz), q.identity(), new T.Vector3().setScalar(on ? 0.45 + rand() * 0.45 : 0)));
      flowers.setColorAt(n, petals[n % 4]);
    }
    group.add(flowers);
    group.userData.z = z - 15;
    chunks.push(group);
    world.add(group);
  }
}

// ── 깃발, 우체통, 안내판, 정상 ─────────────────────────────────
function label(text, back, ink, w = 320, h = 184, size = 104) {
  const c = Object.assign(document.createElement('canvas'), { width: w, height: h });
  const g = c.getContext('2d');
  g.fillStyle = back;
  g.fillRect(0, 0, w, h);
  g.fillStyle = ink;
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.font = `800 ${size}px "Paperlogy 8 ExtraBold", "Paperlogy", "Pretendard Variable", "Malgun Gothic", sans-serif`;
  text.split('\n').forEach((line, n, all) => g.fillText(line, w / 2, h / 2 + 6 + (n - (all.length - 1) / 2) * size * 1.25, w - 24));
  const t = new T.CanvasTexture(c);
  t.colorSpace = T.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
const poleShape = new T.CylinderGeometry(0.075, 0.075, 3.6, 8).translate(0, 1.8, 0);
const baseShape = new T.CylinderGeometry(0.72, 0.8, 0.22, 20).translate(0, 0.1, 0);
const clothShape = new T.BoxGeometry(1.9, 1.09, 0.07).translate(0.98, 0, 0);
const wood = stuff('#7a4a2c'), stone = stuff('#b9c0b8'), cream = stuff('#fff3d6');

function makeFlag(text, color, ink) {
  const g = new T.Group();
  const pole = new T.Mesh(poleShape, wood), base = new T.Mesh(baseShape, stone), knob = new T.Mesh(ball, cream);
  knob.position.y = 3.68;
  knob.scale.setScalar(0.15);
  const plain = stuff(color), front = new T.MeshStandardMaterial({ map: label(text, color, ink), roughness: 0.9 });
  const cloth = new T.Mesh(clothShape, [plain, plain, plain, plain, front, front]);
  cloth.position.y = 2.95;
  g.add(pole, base, knob, cloth);
  g.traverse(x => { x.castShadow = true; });
  g.userData.cloth = cloth;
  return g;
}

let flags = [];
let ids = '';
let shown = null;        // 깃발을 세운 회사
let summit, post, sign;

function clear() {
  world.traverse(x => {
    if (x.isInstancedMesh) x.dispose();
    for (const m of [x.material].flat()) if (m?.map) { m.map.dispose(); m.dispose(); }
  });
  world.children.filter(x => x.isMesh).forEach(x => x.geometry.dispose());
  scene.remove(world);
  world = new T.Group();
  chunks = [];
  scene.add(world);
}

function build() {
  const list = board.flags();
  const length = START + Math.max(list.length, 4) * GAP + 22;
  clear();
  layTrack(length + 30);
  plant(length);
  flags = list.map((item, n) => {
    const s = START + n * GAP, p = at(s), hand = n % 2 ? -1 : 1;
    const tone = board.tone(item);
    const f = makeFlag(board.daysText(item), COLORS[tone], tone === 'gov' ? '#10253a' : '#ffffff');
    const x = p.x + p.side.x * 2.5 * hand, z = p.z + p.side.z * 2.5 * hand;
    f.position.set(x, ground(x, z), z);
    f.userData.cloth.userData.n = n;
    world.add(f);
    return { item, s, group: f, hand };
  });

  summit = new T.Group();
  const hill = new T.Mesh(new T.SphereGeometry(1, 40, 24), stuff('#6fb84a'));
  hill.scale.set(27, 17, 12);
  const goal = makeFlag('투자 유치', '#d8476b', '#ffffff');
  goal.scale.setScalar(2);
  goal.position.y = 16.7;
  summit.add(hill, goal);
  world.add(summit);

  // 날짜 없는 모집은 안내판에, 마감 없는 소식은 우체통에 모아 둔다
  const place = (g, x, z, turn) => {
    g.position.set(x, ground(x, z), z);
    g.rotation.y = turn;
    g.traverse(m => { m.castShadow = true; });
    world.add(g);
    return g;
  };
  const board3 = (text, w, h, back, size) => new T.Mesh(new T.BoxGeometry(w, h, 0.14), [wood, wood, wood, wood, new T.MeshStandardMaterial({ map: label(text, back, '#10253a', 420, 420 * h / w, size), roughness: 0.9 }), wood]);
  sign = new T.Group();
  const panel = board3(`빨리 신청 ${board.count('quick')}\n언제나 신청 ${board.count('always')}`, 2.9, 1.5, '#fff3d6', 60);
  panel.position.y = 1.9;
  for (const x of [-1.1, 1.1]) { const leg = new T.Mesh(poleShape, wood); leg.position.set(x, -1.1, -0.1); sign.add(leg); }
  sign.add(panel);
  const o = at(7);
  place(sign, o.x + 5.2, o.z - 0.5, -0.25);
  post = new T.Group();
  const leg = new T.Mesh(poleShape, wood);
  leg.position.y = -2.2;
  const blue = stuff('#2762d6');
  const body = new T.Mesh(new T.BoxGeometry(1.2, 0.7, 1.5), blue), roof = new T.Mesh(new T.CylinderGeometry(0.6, 0.6, 1.5, 24).rotateX(Math.PI / 2), blue);
  body.position.y = 1.7;
  roof.position.y = 2.05;
  const face = board3(`소식 ${board.count('news')}\n확인 ${board.count('unknown')}`, 1.08, 0.72, '#ffffff', 108);
  face.position.set(0, 1.75, 0.72);
  const arm = new T.Mesh(new T.BoxGeometry(0.07, 0.7, 0.32), stuff('#cf3f0c'));
  arm.position.set(0.66, 2.4, 0.1);
  post.add(leg, body, roof, face, arm);
  place(post, o.x - 5.6, o.z - 2.4, 0.5);
  $('#empty').hidden = list.length > 0;
}

// ── 걷는 캐릭터: 레서판다와 액슬 ──────────────────────────────
const add = (to, shape, mat, x, y, z, sx = 1, sy = sx, sz = sx) => {
  const m = new T.Mesh(shape, mat);
  m.position.set(x, y, z);
  m.scale.set(sx, sy, sz);
  m.castShadow = true;
  to.add(m);
  return m;
};
const fine = new T.SphereGeometry(1, 28, 20);
const heart = new T.MeshStandardMaterial({ transparent: true, roughness: 0.9, visible: false });
document.fonts.ready.then(() => {  // 인형 등에 있는 붉은 하트. 글꼴이 온 뒤에 그려야 글자 모양이 맞다
  const c = Object.assign(document.createElement('canvas'), { width: 256, height: 256 });
  const g = c.getContext('2d');
  g.beginPath();
  g.moveTo(128, 232);
  g.bezierCurveTo(-30, 130, 40, 6, 128, 74);
  g.bezierCurveTo(216, 6, 286, 130, 128, 232);
  g.fillStyle = '#d9281e';
  g.fill();
  g.lineWidth = 9;
  g.strokeStyle = '#1b1b1b';
  g.stroke();
  g.fillStyle = '#ffffff';
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.font = '800 70px "Paperlogy 8 ExtraBold", "Paperlogy", "Pretendard Variable", "Malgun Gothic", sans-serif';
  g.fillText('AXL', 128, 124);
  heart.map = new T.CanvasTexture(c);
  heart.map.colorSpace = T.SRGBColorSpace;
  heart.visible = true;
  heart.needsUpdate = true;
});
const patch = (to, y, z, turn = 0) => {
  const m = new T.Mesh(new T.PlaneGeometry(0.56, 0.56), heart);
  m.position.set(0, y, z);
  m.rotation.y = turn;
  to.add(m);
};

// 어느 캐릭터든 body, head, armL, armR, legL, legR, tail 마디를 가져야 같은 걸음으로 걷는다
function character(build) {
  const root = new T.Group(), parts = {};
  build((name, x, y, z, to = root) => { const g = new T.Group(); g.position.set(x, y, z); to.add(g); parts[name] = g; return g; });
  return { root, parts };
}

const CAST = {
  panda: character(joint => {
    const [rust, white, dark, yellow, blue, tan, red] = ['#c4481f', '#fffaf0', '#33211b', '#f7c21c', '#2762d6', '#e8c39a', '#b3261e'].map(stuff);
    const body = joint('body', 0, 0, 0);
    for (const [y, r] of [[0.72, 0.5], [0.95, 0.53], [1.17, 0.46]]) add(body, fine, yellow, 0, y, 0, r, 0.2, r * 0.88);
    add(body, new T.TorusGeometry(0.3, 0.07, 10, 24).rotateX(Math.PI / 2), red, 0, 1.33, 0);
    patch(body, 0.93, 0.49);
    const head = joint('head', 0, 1.42, 0, body);
    add(head, fine, rust, 0, 0.5, 0, 0.74, 0.64, 0.64);
    for (const x of [-1, 1]) {
      add(head, fine, rust, x * 0.52, 1, -0.04, 0.27, 0.27, 0.14);
      add(head, fine, white, x * 0.52, 0.99, 0.06, 0.17, 0.18, 0.08);
      add(head, fine, white, x * 0.46, 0.33, 0.36, 0.28, 0.23, 0.26);
      add(head, fine, white, x * 0.27, 0.83, 0.5, 0.13, 0.075, 0.06);
      add(head, fine, dark, x * 0.26, 0.56, 0.59, 0.075, 0.105, 0.05);
      add(head, ball, white, x * 0.26 + 0.025, 0.6, 0.635, 0.025);
    }
    add(head, fine, white, 0, 0.35, 0.58, 0.25, 0.17, 0.16);
    add(head, fine, dark, 0, 0.42, 0.74, 0.085, 0.07, 0.05);
    add(head, trunk, stuff('#4c9a2a'), 0, 1.2, 0, 0.16, 0.2, 0.16);
    add(head, fine, stuff('#6db83b'), 0.12, 1.31, 0, 0.26, 0.035, 0.12);
    for (const [name, x] of [['armL', -0.5], ['armR', 0.5]]) {
      const arm = joint(name, x, 1.18, 0, body);
      add(arm, fine, yellow, Math.sign(x) * 0.06, -0.12, 0, 0.19);
      add(arm, fine, yellow, Math.sign(x) * 0.1, -0.33, 0.03, 0.17);
      add(arm, fine, dark, Math.sign(x) * 0.12, -0.52, 0.06, 0.14);
      if (x > 0) add(arm, new T.CylinderGeometry(0.035, 0.035, 1.75, 8), tan, 0.14, -0.36, 0.2);  // 지팡이
    }
    for (const [name, x] of [['legL', -0.23], ['legR', 0.23]]) {
      const leg = joint(name, x, 0.56, 0);
      add(leg, fine, dark, 0, -0.16, 0, 0.18, 0.24, 0.18);
      add(leg, fine, blue, 0, -0.42, 0.07, 0.19, 0.13, 0.26);
    }
    const tail = joint('tail', 0, 0.68, -0.4, body);
    [[0, 0, -0.1, 0.2], [0.06, 0.06, -0.32, 0.23], [0.13, 0.2, -0.52, 0.25], [0.2, 0.42, -0.66, 0.25], [0.26, 0.66, -0.7, 0.22], [0.3, 0.86, -0.66, 0.16]]
      .forEach(([x, y, z, r], n) => add(tail, fine, n % 2 ? tan : rust, x, y, z, r));
  }),
  // 액슬: 더듬이 하나, 작은 귀, 팔 넷이 달린 초록 털뭉치. 등에 하트가 있다
  axl: character(joint => {
    const [fur, limb, inner, bulb, dark, white] = ['#86b52f', '#6f9a2a', '#b9d94a', '#d6f2cf', '#1b1b1b', '#ffffff'].map(stuff);
    const body = joint('body', 0, 0, 0);
    add(body, fine, fur, 0, 0.84, 0, 0.66, 0.72, 0.58);
    for (const x of [-0.36, 0, 0.36]) add(body, fine, fur, x, 0.3, 0, 0.22, 0.2, 0.3);  // 아랫단의 물결
    patch(body, 0.62, -0.57, Math.PI);
    const head = joint('head', 0, 0.9, 0, body);
    for (const x of [-1, 1]) {
      add(head, fine, fur, x * 0.44, 0.52, 0, 0.15, 0.24, 0.1);
      add(head, fine, inner, x * 0.44, 0.52, 0.06, 0.09, 0.17, 0.06);
      add(head, fine, dark, x * 0.21, 0.16, 0.5, 0.07, 0.075, 0.05);
      add(head, ball, white, x * 0.21 + 0.02, 0.19, 0.54, 0.022);
    }
    add(head, trunk, fur, 0, 0.82, 0, 0.2, 0.42, 0.2);
    add(head, fine, bulb, 0, 1.1, 0, 0.11);
    for (const [name, x] of [['armL', -1], ['armR', 1]]) {
      const arm = joint(name, x * 0.6, 0.98, 0, body);
      add(arm, fine, limb, x * 0.16, 0.12, 0, 0.24, 0.13, 0.13);
      add(arm, fine, limb, x * 0.17, -0.18, 0, 0.24, 0.13, 0.13);
    }
    for (const [name, x] of [['legL', -0.22], ['legR', 0.22]]) add(joint(name, x, 0.3, 0), fine, limb, 0, -0.14, 0.04, 0.16, 0.17, 0.2);
    joint('tail', 0, 0.5, -0.5, body);
  }),
};
let panda, parts;  // 지금 걷는 캐릭터
function wear() {
  const next = CAST[board.me] || CAST.panda;
  if (next.root === panda) return;
  if (panda) scene.remove(panda);
  ({ root: panda, parts } = next);
  scene.add(panda);
}
wear();

const clouds = Array.from({ length: 7 }, (_, n) => {
  const puff = new T.Mesh(merge([[ball, '#fff', 0, 0, 0, 3, 1.7, 1.7], [ball, '#fff', 2.6, -0.3, 0.2, 2.1, 1.2, 1.3], [ball, '#fff', -2.7, -0.4, 0.1, 2.2, 1.1, 1.3], [ball, '#fff', 0.9, 0.9, -0.2, 1.9, 1.4, 1.3]]),
    new T.MeshBasicMaterial({ color: '#f7fcff', fog: false }));
  puff.userData = { x: -78 + n * 26, y: 24 + (n * 7) % 11, z: -112 - (n * 13) % 30 };
  scene.add(puff);
  return puff;
});

// ── 걷기 ─────────────────────────────────────────────
let s = 2;               // 판다가 길을 따라온 거리
let stop = -1;           // 서 있거나 가고 있는 깃발. -1은 출발점
let mode = 'wave';       // wave 인사, go 가는 중, rest 깃발 앞, idle 길 위에 멈춤
let running = false;
let paused = calm;       // 멈춤 버튼의 그림은 언제나 이 값 하나만 따른다
let since = 0;           // 지금 모습이 시작된 때
let reading = false;     // 마우스가 카드 위에 있는 동안은 다음으로 떠나지 않는다
let clock = 0;
let hover = null;
let facing = 0;
const eye = new T.Vector3(), look = new T.Vector3();

const spot = n => (n < 0 ? 2 : flags[n].s - 1.5);
const be = next => { mode = next; since = clock; };

function go(n, fast) {
  if (!flags.length) return;
  stop = Math.max(0, Math.min(flags.length - 1, n));
  running = fast;
  hideCard();
  if (calm) { s = spot(stop); be('rest'); showCard(); snap(); return; }
  be('go');
}

function home() {
  fade.classList.add('on');
  setTimeout(() => { if (mode === 'leaving') { s = 2; stop = -1; be('wave'); snap(); } fade.classList.remove('on'); }, calm ? 0 : 420);
  be('leaving');
}

function showCard() {
  const f = flags[stop];
  if (!f) return;
  const card = $('#card');
  board.fillTop(card, f.item);
  card.querySelector('.due').textContent = `${board.dueText(f.item)} 마감`;
  card.querySelector('.target').textContent = f.item.target || f.item.summary || '';
  card.querySelector('.star').setAttribute('aria-pressed', !!f.item.star);
  card.querySelector('.star').className = `round star${board.by(f.item, 'star')}`;
  card.hidden = false;
}
const hideCard = () => { $('#card').hidden = true; reading = false; };

function headline() {
  const f = flags[Math.max(0, stop)];
  if (!f) { $('#headline').textContent = '오늘은 쉬어 가는 날'; return; }
  const today = flags.filter(x => board.daysLeft(x.item) === 0).length;
  $('#headline').textContent = board.daysLeft(f.item) === 0 ? `오늘 마감 공고 ${today}건` : `다음 목표까지 ${board.daysText(f.item)}`;
}

function pause(on) {
  paused = calm || on;
  drawWalk();
  if (paused && mode === 'go') be('idle');
}

// 사람이 깃발을 고르면 거기까지 달려가서 멈춘다. 다시 걷기는 버튼 한 번이다
function choose(n) { pause(true); go(n, true); }

function step(dt) {
  if (mode === 'go') {
    const goal = spot(stop), speed = (running ? Math.max(9, Math.abs(goal - s) * 1.6) : 2.5) * dt;
    if (Math.abs(goal - s) <= speed) {
      s = goal;
      be('rest');
      showCard();
      headline();
    } else s += Math.sign(goal - s) * speed;
    return;
  }
  if (paused || !flags.length || $('dialog[open]')) return;
  if (mode === 'wave' && clock - since > 3) go(0, false);
  else if (mode === 'rest' && !reading && clock - since > 4) stop + 1 < flags.length ? go(stop + 1, false) : home();
  else if (mode === 'idle') go(Math.max(0, stop), false);
}

function pose() {
  const p = at(s), moving = mode === 'go';
  const x = p.x - p.side.x * 0.2, z = p.z - p.side.z * 0.2;
  const beat = clock * (running ? 13 : 7.5), swing = moving ? (running ? 0.95 : 0.6) : 0;
  panda.position.set(x, ground(x, z) + 0.08 + (moving ? Math.abs(Math.sin(beat)) * (running ? 0.16 : 0.07) : 0), z);
  const ahead = Math.atan2(p.side.z, -p.side.x) + (moving && spot(stop) < s ? Math.PI : 0);  // 길이 뻗은 쪽
  const want = moving ? Math.atan2(Math.sin(ahead), Math.cos(ahead)) : Math.atan2(eye.x - x, eye.z - z) + 0.15;
  facing += Math.atan2(Math.sin(want - facing), Math.cos(want - facing)) * 0.12;
  panda.rotation.y = facing;
  panda.rotation.z = moving ? Math.sin(beat) * 0.04 : 0;
  parts.legL.rotation.x = Math.sin(beat) * swing;
  parts.legR.rotation.x = -Math.sin(beat) * swing;
  const waving = mode === 'wave' || mode === 'leaving';
  parts.armL.rotation.set(waving ? 0 : -Math.sin(beat) * swing, 0, waving ? -2.5 + Math.sin(clock * 9) * 0.3 : -0.25);
  parts.armR.rotation.set(moving ? Math.sin(beat) * swing * 0.5 : 0, 0, 0.25);
  const breath = Math.sin(clock * 2.2) * 0.012;
  parts.body.scale.set(1 + breath, 1 - breath, 1 + breath);
  parts.head.rotation.z = moving ? 0 : Math.sin(clock * 1.3) * 0.05;
  parts.tail.rotation.y = Math.sin(clock * (moving ? 6 : 2)) * 0.3;
}

let lift = 0;
function aim(ease) {
  const p = at(s), far = at(s + 17), tall = camera.aspect < 1.2;
  const wantEye = new T.Vector3(tall ? p.x + 1.2 : p.x * 0.8 + far.x * 0.1 + 2.6, 0, p.z + 14.5);
  wantEye.y = Math.max(ground(p.x, p.z) + 6.2, ground(wantEye.x, wantEye.z) + 3);
  const wantLook = new T.Vector3(tall ? p.x * 0.8 + far.x * 0.2 + 1.2 : p.x * 0.5 + far.x * 0.35 + 3.2, ground(far.x, far.z) + (tall ? -1 : 0.5), far.z);
  eye.lerp(wantEye, ease);
  look.lerp(wantLook, ease);
  // 좁은 화면에서는 아래에 뜬 카드가 판다를 가리므로 그림을 통째로 올린다
  lift += ((innerWidth < 760 && !$('#card').hidden ? 130 : 0) - lift) * ease;
  camera.setViewOffset(innerWidth, innerHeight, 0, Math.round(lift), innerWidth, innerHeight);
  camera.position.copy(eye);
  camera.lookAt(look);
  sun.position.set(eye.x - 26, eye.y + 42, eye.z + 6);
  sun.target.position.set(eye.x, eye.y - 5, eye.z - 24);
  // 정상 깃발은 어디에 서 있어도 화면 위쪽에 보이게 둔다
  const tilt = Math.atan2(look.y - eye.y, Math.hypot(look.x - eye.x, look.z - eye.z)) + T.MathUtils.degToRad(camera.fov / 2) * (tall ? 0.74 : 0.9);
  summit.position.set(eye.x + (look.x - eye.x) * 0.9 + 6, eye.y + Math.tan(tilt) * 96 - 24, eye.z - 96);
  for (const thing of [post, sign]) thing.visible = thing.position.z < panda.position.z + 2;
  for (const c of chunks) c.visible = c.userData.z < eye.z + 25 && c.userData.z > eye.z - SHOW;
  for (const f of flags) f.group.visible = f.group.position.z < panda.position.z + 2.5 && f.group.position.z > eye.z - SHOW;
  for (const c of clouds) c.position.set(eye.x * 0.9 + c.userData.x + Math.sin(clock * 0.03 + c.userData.x) * 6, eye.y + c.userData.y, eye.z + c.userData.z);
}
const snap = () => { aim(1); pose(); draw(); };

const spotOnScreen = v => {
  const p = v.clone().project(camera);
  return [(p.x + 1) / 2 * innerWidth, (1 - p.y) / 2 * innerHeight];
};

function overlays() {
  const card = $('#card');
  if (innerWidth < 760) card.style.translate = '';  // 좁은 화면에서는 아래에 붙인다
  else if (!card.hidden && flags[stop]) {
    const [x, y] = spotOnScreen(flags[stop].group.position.clone().add(new T.Vector3(2.1, 2.9, 0)));
    const w = card.offsetWidth, h = card.offsetHeight;
    const bear = spotOnScreen(panda.position.clone().add(new T.Vector3(0.9, 1, 0)))[0];  // 판다를 가리지 않게 함
    const right = Math.max(x, bear) + 20;
    const left = right + w > innerWidth - 24 ? Math.min(x - 150, bear - 160) - w : right;
    card.style.translate = `${Math.round(Math.max(24, left))}px ${Math.round(Math.max(200, Math.min(innerHeight - h - 112, y - 60)))}px`;
  }
  const tip = $('#tip');
  tip.hidden = !hover || (hover.n === stop && !card.hidden);
  if (!tip.hidden) {
    tip.textContent = hover.text;
    tip.style.translate = `${Math.min(innerWidth - 320, hover.x + 16)}px ${hover.y - 56}px`;
  }
}

function draw() {
  renderer.render(scene, camera);
  overlays();
}

// 느린 PC에서는 그림자와 선명도를 차례로 낮춘다
let slow = 0, frames = 0;
window.hikeStats = { get at() { return Math.round(s * 10) / 10; }, get mode() { return mode; }, fps: 0, level: 0 };
function watchSpeed(ms) {
  slow += ms;
  if (++frames < 120) return;
  const fps = 1000 / (slow / frames);
  hikeStats.fps = Math.round(fps);
  slow = frames = 0;
  if (fps > 45 || hikeStats.level > 1) return;
  hikeStats.level++;
  if (hikeStats.level === 1) renderer.setPixelRatio(1);
  else { sun.castShadow = false; }
}

let before = 0;
const visible = () => document.body.dataset.view === 'hike' && !document.hidden;
function frame(time) {
  if (!visible()) { before = 0; return; }
  requestAnimationFrame(frame);
  const ms = before ? time - before : 16;
  before = time;
  if (ms < 250) watchSpeed(ms);  // 창이 가려져 브라우저가 늦춘 때는 세지 않는다
  const dt = Math.min(ms, 60) / 1000;
  clock += dt;
  step(dt);
  aim(1 - Math.exp(-dt * 2.6));
  pose();
  flags.forEach((f, n) => { if (f.group.visible) f.group.userData.cloth.rotation.y = Math.sin(clock * 1.8 + n) * 0.11; });
  draw();
}
let alive = false;
function wake() {
  if (!visible()) { alive = false; return; }
  size();
  if (!alive) snap();  // 다른 화면에 있는 동안 회사가 바뀌면 카메라가 멀리 남아 있다
  if (calm) return;
  if (!alive) { alive = true; before = 0; requestAnimationFrame(frame); }
}

function size() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.fov = camera.aspect < 1.2 ? 52 : 38;
  camera.updateProjectionMatrix();
}

// ── 사람의 조작 ──────────────────────────────────────────
const ray = new T.Raycaster();
function pick(e) {
  ray.setFromCamera(new T.Vector2(e.clientX / innerWidth * 2 - 1, 1 - e.clientY / innerHeight * 2), camera);
  const cloths = flags.filter(f => f.group.visible).map(f => f.group.userData.cloth);
  const hit = ray.intersectObjects([...cloths, post, sign].filter(Boolean), true)[0]?.object;
  if (!hit) return null;
  if (hit.userData.n !== undefined) {
    const { item } = flags[hit.userData.n];
    return { n: hit.userData.n, text: `${item.org}: ${item.title}`, x: e.clientX, y: e.clientY };
  }
  const mail = hit.parent === post;
  const check = mail && board.count('unknown') > 0;  // 마감을 확인해야 하는 글이 소식보다 먼저다
  return { tab: check ? 'unknown' : mail ? 'news' : 'always', text: check ? '마감 확인이 필요한 글 보기' : mail ? '마감 없는 소식 보기' : '날짜 없이 신청받는 곳 보기', x: e.clientX, y: e.clientY };
}
let last = [0, 0];
box.addEventListener('pointermove', e => {
  if (Math.hypot(e.clientX - last[0], e.clientY - last[1]) < 3) return;  // 책상 진동에 멈추지 않게 함
  last = [e.clientX, e.clientY];
  hover = pick(e);
  box.style.cursor = hover ? 'pointer' : '';
  if (calm) overlays();
});
box.addEventListener('pointerleave', () => { hover = null; overlays(); });
box.addEventListener('click', e => {
  const hit = pick(e);
  if (hit?.tab) board.openTab(hit.tab);
  else if (hit) choose(hit.n);
});
let turned = 0;
box.addEventListener('wheel', e => {
  e.preventDefault();
  if (performance.now() - turned < 350 || Math.abs(e.deltaY) < 4) return;
  turned = performance.now();
  choose(stop + Math.sign(e.deltaY));
}, { passive: false });
addEventListener('keydown', e => {
  if (!visible() || $('dialog[open]') || e.target.closest('button, a, input')) return;
  const move = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key];
  if (move) { e.preventDefault(); choose(stop + move); }
  else if (e.key === 'Enter' && flags[stop]) { e.preventDefault(); board.select(flags[stop].item.id); }  // 막지 않으면 같은 엔터가 닫기 버튼까지 누른다
  else if (e.key === 'Escape') { hideCard(); pause(true); be('idle'); }
});
$('#card .more').onclick = () => board.select(flags[stop].item.id);
$('#card .out').onclick = () => {
  board.exclude(flags[stop].item, 1);  // 깃발이 바로 뽑히고 stop은 다음 깃발을 가리킨다
  $('#scene').focus({ preventScroll: true });
  if (flags[stop]) go(stop, false);
};
$('#card .star').onclick = () => board.saveMark(flags[stop].item.id, { star: flags[stop].item.star ? 0 : 1 });
$('#card').addEventListener('pointerenter', e => { reading = e.pointerType === 'mouse'; });
$('#card').addEventListener('pointerleave', () => { reading = false; });

const walk = $('#walk');
function drawWalk() {
  walk.setAttribute('aria-label', paused ? '걷기' : '멈추기');
  walk.replaceChildren(board.icon(paused ? 'play' : 'pause'));
}
walk.hidden = calm;
walk.onclick = () => {
  pause(!paused);
  if (paused || mode === 'leaving') return;
  if (stop >= 0 && s !== spot(stop)) go(stop, false);  // 가던 길이면 이어서 간다
  else stop + 1 < flags.length ? go(stop + 1, false) : home();
};

function refresh() {
  wear();
  const list = board.flags();
  const next = [board.company, board.count('quick'), board.count('always'), board.count('news'), board.count('unknown'), ...list.map(i => i.id + board.daysText(i) + board.tone(i))].join();
  if (next === ids) {  // 별표처럼 깃발이 그대로인 변화는 다시 짓지 않는다
    list.forEach((item, n) => { flags[n].item = item; });
    if (flags[stop] && !$('#card').hidden) showCard();
  } else {
    // 걷던 자리를 지킨다. 가던 깃발이 사라졌으면 그다음 깃발이 목표가 된다
    const ahead = stop < 0 || shown !== board.company ? [] : flags.slice(stop).map(f => f.item.id);
    const behind = stop < 0 ? 0 : s - spot(stop);
    const open = !$('#card').hidden;
    ids = next;
    shown = board.company;
    build();
    const goal = ahead.find(id => flags.some(f => f.item.id === id));
    stop = goal === undefined ? -1 : flags.findIndex(f => f.item.id === goal);
    hideCard();
    if (stop < 0) { s = spot(-1); be('wave'); }
    else {
      const same = goal === ahead[0];
      s = Math.max(spot(-1), spot(stop) + (same || behind ? behind : -GAP));
      if (same && open) { be('rest'); showCard(); }
      else if (mode !== 'go' && mode !== 'leaving') be('idle');
    }
    if (visible()) { size(); snap(); }
  }
  headline();
  wake();
}

drawWalk();
board.onChange(refresh);
addEventListener('resize', () => { if (visible()) { size(); snap(); } });
document.addEventListener('visibilitychange', wake);
refresh();
