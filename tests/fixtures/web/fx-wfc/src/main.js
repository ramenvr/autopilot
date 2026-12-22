import { createScene, panel } from 'aura-kit';
import { DEFAULT_TILES, DEFAULT_RULES, compile } from './tiles.js';
import { generate, DX, DZ, DY, OPP } from './wfc.js';
import { createBuilder, CS, CH, RAMP, dirOf } from './build.js';

const $ = (id) => document.getElementById(id);
const S = createScene({ container: $('app'), background: '#0d1016' });
const { THREE, scene, camera, controls, renderer, onFrame } = S;
const builder = createBuilder();

let gen = null, mode = 'orbit', playStep = 0, seed = 1, lastSig = '', lastDims = '';
let tilesText = JSON.stringify(DEFAULT_TILES).replace(/\},\{/g, '},\n{').replace(/^\[/, '[\n').replace(/\]$/, '\n]');
let rulesText = DEFAULT_RULES;
const dungeon = new THREE.Group(); scene.add(dungeon);
let cellGroups = [], cubes = [];
const cubeGeo = new THREE.BoxGeometry(CS * 0.9, CH * 0.9, CS * 0.9);
const cubeMat = new THREE.MeshBasicMaterial({ color: '#4fa3ff', transparent: true, opacity: 0.22, depthWrite: false });
const walk = { x: 0, z: 0, lv: 0, yaw: 0, pitch: 0, anim: null };
let saved = null, visKey = '', prevUp = false, prevDown = false;

AuraSlice.expose('stats', () => ({
  mode, ok: gen ? gen.ok : false, attempts: gen ? gen.attempts : 0, total: gen ? gen.total : 0, playStep,
  x: walk.x, z: walk.z, lv: walk.lv, yaw: walk.yaw, camYaw: camera.rotation.y, camPitch: camera.rotation.x, climbing: !!walk.anim,
  tiles: gen ? gen.T : 0, cells: gen ? gen.W * gen.D * gen.L : 0, camY: camera.position.y,
}));
AuraSlice.expose('levelsUsed', () => {
  if (!gen || !gen.ok) return 0;
  const set = new Set();
  for (let i = 0; i < gen.grid.length; i++) { const t = gen.tiles[gen.grid[i]]; if (t.sockets[4] === 'v') set.add(Math.floor(i / (gen.W * gen.D))); }
  return set.size;
});

const p = panel([
  { key: 'width', label: 'Grid width', type: 'range', default: 9, min: 4, max: 16, step: 1 },
  { key: 'depth', label: 'Grid depth', type: 'range', default: 9, min: 4, max: 16, step: 1 },
  { key: 'levels', label: 'Levels', type: 'range', default: 3, min: 1, max: 5, step: 1 },
  { key: 'solid', label: 'Rock density', type: 'range', default: 1, min: 0.2, max: 4, step: 0.1 },
  { key: 'showLevels', label: 'Show up to level', type: 'range', default: 5, min: 1, max: 5, step: 1 },
  { key: 'animate', label: 'Animate generation', type: 'toggle', default: true },
  { key: 'speed', label: 'Steps / second', type: 'range', default: 50, min: 5, max: 400, step: 5 },
], { title: 'Generator', position: 'top-right' });

const KEYMAP = {
  forward: ['KeyW', 'ArrowUp'], back: ['KeyS', 'ArrowDown'], left: ['KeyA'], right: ['KeyD'],
  turnL: ['ArrowLeft'], turnR: ['ArrowRight'], climbUp: ['KeyE'], climbDown: ['KeyQ'],
};
const down = new Set();
const input = { held: (n) => KEYMAP[n].some((c) => down.has(c)), update() {} };
const isTyping = (e) => e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
window.addEventListener('keydown', (e) => {
  if (isTyping(e)) return;
  down.add(e.code);
  if (mode === 'walk' && /^(Arrow|Key[WASDQE])/.test(e.code)) e.preventDefault();
});
window.addEventListener('keyup', (e) => { down.delete(e.code); });
window.addEventListener('blur', () => down.clear());

const torch = new THREE.PointLight(0xffd29a, 40, 18, 2);
camera.add(torch); scene.add(camera);
const lights = []; scene.traverse(o => { if (o.isLight && o !== torch) lights.push([o, o.intensity]); });
torch.visible = false;

function setStatus(t, err) { $('status').textContent = t; $('status').className = err ? 'err' : ''; }
function save(k, v) { try { AuraSlice.state.set(k, v); } catch (e) {} }

// ---------- generation ----------
function regenerate() {
  const c = compile(tilesText, rulesText);
  if (c.error) { $('edErr').textContent = c.error; setStatus('Tile set error: ' + c.error, true); return false; }
  $('edErr').textContent = '';
  const v = p.values, W = v.width, D = v.depth, L = v.levels;
  lastSig = [W, D, L, v.solid].join('|');
  const t0 = performance.now();
  gen = generate({ W, D, L, seed, tiles: c.tiles, ok: c.ok, edgeOk: c.edgeOk, solidScale: v.solid });
  const ms = Math.round(performance.now() - t0);
  dungeon.clear(); cellGroups = []; cubes = []; visKey = '';
  if (!gen.ok) { setStatus(`Failed after ${gen.attempts} attempts — tile set too constrained (${ms} ms)`, true); return false; }
  for (let i = 0; i < gen.grid.length; i++) {
    const x = i % W, z = Math.floor(i / W) % D, y = Math.floor(i / (W * D));
    const g = builder.cell(gen.tiles[gen.grid[i]], y, y > 0 ? gen.tiles[gen.grid[i - W * D]] : null);
    if (g) { g.position.set(x * CS, y * CH, z * CS); g.visible = false; dungeon.add(g); }
    cellGroups.push(g);
    const cube = new THREE.Mesh(cubeGeo, cubeMat);
    cube.position.set(x * CS, y * CH + CH / 2, z * CS); cube.visible = false; dungeon.add(cube); cubes.push(cube);
  }
  playStep = v.animate ? 0 : gen.total;
  setStatus(`${W}×${D}×${L} · seed ${seed} · ${gen.T} tile variants · ${gen.total} collapses · ${gen.attempts} attempt(s) · ${ms} ms`);
  const dims = [W, D, L].join('x');
  if (dims !== lastDims && mode === 'orbit') { lastDims = dims; frameCamera(); }
  if (mode === 'walk') enterWalk();
  return true;
}
function frameCamera() {
  const W = gen.W, D = gen.D, L = gen.L;
  const cx = (W - 1) * CS / 2, cz = (D - 1) * CS / 2, cy = L * CH / 2, R = Math.max(W, D) * CS;
  controls.target.set(cx, cy, cz);
  camera.position.set(cx + R * 0.75, cy + R * 0.9, cz + R * 0.95);
  camera.lookAt(controls.target); controls.update();
}

// ---------- visibility / playback ----------
function applyVisibility() {
  if (!gen || !gen.ok) return;
  const k = Math.floor(playStep), show = mode === 'walk' ? 99 : p.values.showLevels;
  const key = k + '|' + show + '|' + mode;
  if (key === visKey) return; visKey = key;
  const { W, D, T } = gen, snap = gen.snaps[Math.min(k, gen.snaps.length - 1)], playing = k < gen.total && mode === 'orbit';
  for (let i = 0; i < cellGroups.length; i++) {
    const lv = Math.floor(i / (W * D)), rev = gen.stepOf[i] <= k, vis = lv < show;
    if (cellGroups[i]) cellGroups[i].visible = rev && vis;
    const cube = cubes[i];
    if (playing && !rev && vis) { cube.visible = true; const e = snap[i] / T; cube.scale.setScalar(0.15 + 0.85 * e); cubeMat.color.set('#4fa3ff'); }
    else cube.visible = false;
  }
}

// ---------- walking ----------
AuraSlice.expose('rampProbe', () => {
  if (!gen || !gen.ok) return null;
  for (let i = 0; i < gen.grid.length; i++) {
    const t = gen.tiles[gen.grid[i]];
    if (t.sockets[4] !== 'v') continue;
    const x = i % gen.W, z = Math.floor(i / gen.W) % gen.D, y = Math.floor(i / (gen.W * gen.D)), d = dirOf(t);
    const at = (s) => groundAt(x * CS - DX[d] * -s * -1 + 0, 0, 0) && 0;
    const pt = (s) => groundAt(x * CS - DX[d] * s, z * CS - DZ[d] * s, y);
    return { lv: y, low: pt(-2), mid: pt(-0.6), top: pt(0.8), flat: y * CH + 0.2, next: (y + 1) * CH + 0.2 };
  }
  return null;
});
const tileAt = (x, z, lv) => (x < 0 || z < 0 || lv < 0 || x >= gen.W || z >= gen.D || lv >= gen.L) ? null : gen.tiles[gen.grid[(lv * gen.D + z) * gen.W + x]];
function connected(cx, cz, lv, d) {
  const a = tileAt(cx, cz, lv), b = tileAt(cx + DX[d], cz + DZ[d], lv);
  return !!a && !!b && a.sockets[d] === 'o' && b.sockets[OPP[d]] === 'o';
}
function pickStart() {
  const { W, D, L } = gen, N = W * D * L, comp = new Int32Array(N).fill(-1);
  const walkable = (t) => t.sockets.slice(0, 4).includes('o') || t.sockets[4] === 'v' || t.sockets[5] === 'v' || t.sockets.includes('w');
  let best = null;
  for (let s = 0; s < N; s++) {
    if (comp[s] >= 0 || !walkable(gen.tiles[gen.grid[s]])) continue;
    const list = [s]; comp[s] = s;
    for (let h = 0; h < list.length; h++) {
      const i = list[h], x = i % W, z = Math.floor(i / W) % D, y = Math.floor(i / (W * D));
      const t = gen.tiles[gen.grid[i]];
      const tryN = (n) => { if (comp[n] < 0) { comp[n] = s; list.push(n); } };
      for (let d = 0; d < 4; d++) if (connected(x, z, y, d)) tryN((y * D + z + DZ[d]) * W + x + DX[d]);
      if (t.sockets[4] === 'v' && y + 1 < L && tileAt(x, z, y + 1).sockets[5] === 'v') tryN(i + W * D);
      if (t.sockets[5] === 'v' && y > 0 && tileAt(x, z, y - 1).sockets[4] === 'v') tryN(i - W * D);
    }
    if (!best || list.length > best.length) best = list;
  }
  if (!best) return null;
  best.sort((a, b) => a - b);
  const flat = best.find((i) => { const t = gen.tiles[gen.grid[i]]; return t.sockets[4] !== 'v' && t.sockets[5] !== 'v'; });
  return flat !== undefined ? flat : best[0];
}
function enterWalk() {
  if (!gen || !gen.ok) return;
  const i = pickStart(); if (i === null) { setStatus('Nothing walkable in this dungeon', true); return; }
  if (mode !== 'walk') {
    saved = { pos: camera.position.clone(), quat: camera.quaternion.clone(), fov: camera.fov, tgt: controls.target.clone() };
    lights.forEach(([l, v]) => { l.intensity = v * 0.3; });
    torch.visible = true; controls.enabled = false;
    if (!controls._origUpdate) { controls._origUpdate = controls.update; }
    controls.update = () => false; // OrbitControls.update() would re-aim the camera at its target every frame
    camera.fov = 75; camera.near = 0.05; camera.updateProjectionMatrix();
  }
  mode = 'walk'; playStep = gen.total; visKey = '';
  const W = gen.W, D = gen.D;
  const x = i % W, z = Math.floor(i / W) % D, y = Math.floor(i / (W * D));
  walk.x = x * CS; walk.z = z * CS; walk.lv = y; walk.anim = null; walk.pitch = 0; walk.gy = y * CH + 0.2;
  let face = 0; for (let d = 0; d < 4; d++) if (connected(x, z, y, d)) { face = d; break; }
  walk.yaw = Math.atan2(-DX[face], -DZ[face]);
  $('walk').textContent = 'Overview (F)'; $('hint').hidden = false;
}
function exitWalk() {
  if (mode !== 'walk') return;
  if (document.pointerLockElement) document.exitPointerLock();
  mode = 'orbit'; visKey = '';
  lights.forEach(([l, v]) => { l.intensity = v; });
  torch.visible = false; controls.enabled = true;
  if (controls._origUpdate) { controls.update = controls._origUpdate; controls._origUpdate = null; }
  if (saved) { camera.position.copy(saved.pos); camera.quaternion.copy(saved.quat); camera.fov = saved.fov; camera.near = 0.1; camera.updateProjectionMatrix(); controls.target.copy(saved.tgt); controls.update(); }
  $('walk').textContent = 'Walk (F)'; $('hint').hidden = true;
}
function moveAxis(axis, delta) {
  if (!delta) return;
  const r = 0.4, th = 0.3, sgn = Math.sign(delta);
  const cx = Math.round(walk.x / CS), cz = Math.round(walk.z / CS);
  let pos = (axis === 'x' ? walk.x : walk.z) + delta;
  const d = axis === 'x' ? (sgn > 0 ? 1 : 3) : (sgn > 0 ? 2 : 0);
  if (!connected(cx, cz, walk.lv, d)) {
    const edge = ((axis === 'x' ? cx : cz) + sgn * 0.5) * CS, lim = edge - sgn * (th + r);
    if ((pos - lim) * sgn > 0) pos = lim;
  }
  const nx = axis === 'x' ? pos : walk.x, nz = axis === 'z' ? pos : walk.z;
  const g = groundAt(nx, nz, walk.lv);
  if (Math.abs(g - walk.gy) > 0.6) return; // ramp side / drop-off: blocked
  walk.x = nx; walk.z = nz;
}
// Floor height at a point: flat cell floors, or the ramp surface where a cell has a ramp up / one passes through its floor.
function groundAt(x, z, lv) {
  const cx = Math.round(x / CS), cz = Math.round(z / CS), t = tileAt(cx, cz, lv);
  const flat = lv * CH + 0.2;
  if (!t) return flat;
  let rt = null, base = lv;
  if (t.sockets[4] === 'v' && lv + 1 < gen.L) rt = t;
  else if (t.sockets[5] === 'v' && lv > 0) { const b = tileAt(cx, cz, lv - 1); if (b && b.sockets[4] === 'v') { rt = b; base = lv - 1; } }
  if (!rt) return flat;
  const d = dirOf(rt), lx = x - cx * CS, lz = z - cz * CS;
  const s = -(lx * DX[d] + lz * DZ[d]), lat = Math.abs(lx * DZ[d] - lz * DX[d]);
  if (lat > RAMP.half || s < RAMP.s0 || s > RAMP.s1 + 1e-6) return flat;
  return base * CH + 0.2 + Math.min(1, Math.max(0, (s - RAMP.s0) / (RAMP.s1 - RAMP.s0))) * CH;
}
function walkFrame(dt) {
  dt = Math.min(dt, 0.05);
  const eye = 1.6;
  {
    const turn = (input.held('turnL') ? 1 : 0) - (input.held('turnR') ? 1 : 0);
    walk.yaw += turn * 1.9 * dt;
    const f = (input.held('forward') ? 1 : 0) - (input.held('back') ? 1 : 0);
    const s = (input.held('right') ? 1 : 0) - (input.held('left') ? 1 : 0);
    const sp = 3.2 * dt, sy = Math.sin(walk.yaw), cy = Math.cos(walk.yaw);
    const dx = (-sy * f + cy * s) * sp, dz = (-cy * f - sy * s) * sp;
    moveAxis('x', dx); moveAxis('z', dz);
    walk.gy = groundAt(walk.x, walk.z, walk.lv);
    if (walk.gy > walk.lv * CH + 0.2 + CH / 2 && walk.lv + 1 < gen.L) walk.lv++;
    else if (walk.gy < walk.lv * CH + 0.2 - CH / 2 && walk.lv > 0) walk.lv--;
    camera.position.set(walk.x, walk.gy + eye, walk.z);
    const t = tileAt(Math.round(walk.x / CS), Math.round(walk.z / CS), walk.lv);
    const h = 'WASD move · click view for mouse look (Esc releases) · ←/→ turn · F: overview · walk up the wooden ramps' + `  [level ${walk.lv + 1}/${gen.L}]`;
    if ($('hint').textContent !== h) $('hint').textContent = h;
  }
  camera.rotation.set(walk.pitch, walk.yaw, 0, 'YXZ');
}
let drag = null;
const locked = () => document.pointerLockElement === renderer.domElement;
const look = (dx, dy) => {
  walk.yaw -= dx * 0.0025; walk.pitch = Math.max(-1.4, Math.min(1.4, walk.pitch - dy * 0.0025));
};
renderer.domElement.tabIndex = 0;
renderer.domElement.addEventListener('pointerdown', (e) => {
  if (mode !== 'walk') return;
  window.focus(); renderer.domElement.focus();
  drag = { x: e.clientX, y: e.clientY };
  try { renderer.domElement.setPointerCapture(e.pointerId); } catch (err) {}
  try { const r = renderer.domElement.requestPointerLock(); if (r && r.catch) r.catch(() => {}); } catch (err) {}
});
renderer.domElement.style.touchAction = 'none';
let lastLook = 0;
function onMove(e) {
  if (mode !== 'walk') return;
  if (e.timeStamp === lastLook) return; // same hardware event seen as pointer + mouse
  if (locked()) {
    const mx = e.movementX || 0, my = e.movementY || 0;
    if (mx || my) { lastLook = e.timeStamp; look(mx, my); }
    return;
  }
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  drag = { x: e.clientX, y: e.clientY };
  if (dx || dy) { lastLook = e.timeStamp; look(dx, dy); }
}
window.addEventListener('pointermove', onMove);
window.addEventListener('mousemove', onMove);
window.addEventListener('pointerup', () => { drag = null; });
window.addEventListener('pointercancel', () => { drag = null; });
window.addEventListener('keydown', (e) => {
  if (e.target && /INPUT|TEXTAREA/.test(e.target.tagName)) return;
  if (e.code === 'KeyF') toggleWalk(); else if (e.code === 'Escape' && !locked()) exitWalk();
});
function toggleWalk() { mode === 'walk' ? exitWalk() : enterWalk(); }

// ---------- frame ----------
onFrame((dt) => {
  if (gen && gen.ok && mode === 'orbit' && playStep < gen.total) playStep = Math.min(gen.total, playStep + dt * p.values.speed);
  if (mode === 'walk' && gen && gen.ok) walkFrame(dt);
  applyVisibility();
  input.update();
});

// ---------- UI ----------
function newSeed(s) { seed = s; $('seed').value = s; save('seed', s); }
$('regen').onclick = () => { newSeed(Math.floor(Math.random() * 99999)); regenerate(); };
$('seed').onchange = () => { newSeed(Math.floor(Number($('seed').value)) || 0); regenerate(); };
$('walk').onclick = toggleWalk;
$('edit').onclick = () => { $('editor').hidden = !$('editor').hidden; };
$('apply').onclick = () => {
  tilesText = $('tiles').value; rulesText = $('rules').value;
  const c = compile(tilesText, rulesText); if (c.error) { $('edErr').textContent = c.error; return; }
  save('tiles', tilesText); save('rules', rulesText); regenerate();
};
$('reset').onclick = () => {
  tilesText = JSON.stringify(DEFAULT_TILES).replace(/\},\{/g, '},\n{').replace(/^\[/, '[\n').replace(/\]$/, '\n]');
  rulesText = DEFAULT_RULES; $('tiles').value = tilesText; $('rules').value = rulesText;
  save('tiles', tilesText); save('rules', rulesText); regenerate();
};
let tm = 0;
p.onChange(() => {
  const v = p.values, sig = [v.width, v.depth, v.levels, v.solid].join('|');
  if (sig !== lastSig) { clearTimeout(tm); tm = setTimeout(regenerate, 250); }
});

// ---------- boot ----------
await p.restored;
const [sv, tv, rv] = await Promise.all([AuraSlice.state.get('seed'), AuraSlice.state.get('tiles'), AuraSlice.state.get('rules')]);
if (sv && typeof sv.value === 'number') seed = sv.value;
if (tv && typeof tv.value === 'string') tilesText = tv.value;
if (rv && typeof rv.value === 'string') rulesText = rv.value;
tilesText = tilesText.trim();
$('seed').value = seed; $('tiles').value = tilesText; $('rules').value = rulesText;
regenerate();
