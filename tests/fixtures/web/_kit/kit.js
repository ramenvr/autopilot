// A small stand-in for the Slice kit the fixture pages import as 'aura-kit', for Autopilot's tests only. It has just what
// the three fixtures use: createScene (a renderer, a scene, a camera, orbit controls and a frame loop), panel (labelled
// inputs over the canvas, with values and onChange), fpsMeter and createInput (held keys and mouse buttons, key axes).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// A renderer drawing `scene` with `camera` every frame, in `container` (or a full-page box), and the frame's callbacks.
export function createScene(opts = {}) {
  let container = opts.container;
  if (!container) {
    container = document.createElement('div');
    container.style.cssText = 'position:fixed;inset:0;';
    document.body.appendChild(container);
  }
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.domElement.style.cssText = 'display:block;width:100%;height:100%;';
  container.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(opts.background === undefined ? 0x0b0b10 : opts.background);
  if (opts.lights !== false) {
    scene.add(new THREE.HemisphereLight(0xffffff, 0x444466, 1.2));
    const sun = new THREE.DirectionalLight(0xffffff, 2);
    sun.position.set(4, 8, 6);
    scene.add(sun);
  }
  const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 1000);
  camera.position.set(3, 2, 5);
  camera.lookAt(0, 0, 0);
  const controls = opts.controls === 'none' ? null : new OrbitControls(camera, renderer.domElement);

  function resize() {
    const w = Math.max(1, container.clientWidth || innerWidth), h = Math.max(1, container.clientHeight || innerHeight);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  resize();
  addEventListener('resize', resize);

  const frameFns = new Set();
  let last = -1, start = -1;
  renderer.setAnimationLoop((now) => {
    if (start < 0) start = last = now;
    const dt = Math.max(0, (now - last) / 1000);
    last = now;
    for (const fn of inputTicks) fn();
    for (const fn of Array.from(frameFns)) fn(dt, (now - start) / 1000);
    if (controls && controls.enabled !== false) controls.update();
    renderer.render(scene, camera);
  });
  return {
    THREE, scene, camera, renderer, controls, resize,
    onFrame(fn) { frameFns.add(fn); return () => frameFns.delete(fn); },
  };
}

// A box of labelled inputs (range, number, toggle, select) whose current values are `values`; onChange(fn) hears edits.
export function panel(spec, opts = {}) {
  const box = document.createElement('div');
  box.className = 'aura-panel';
  const corner = opts.position === 'top-left' ? 'left:12px;top:12px' : opts.position === 'bottom-left' ? 'left:12px;bottom:12px'
    : opts.position === 'bottom-right' ? 'right:12px;bottom:12px' : 'right:12px;top:12px';
  box.style.cssText = `position:fixed;${corner};padding:8px;background:rgba(0,0,0,.6);color:#eee;font:12px sans-serif;z-index:10`;
  if (opts.title) box.appendChild(Object.assign(document.createElement('div'), { textContent: opts.title }));
  const values = {}, listeners = [];
  for (const item of spec) {
    values[item.key] = item.default;
    const row = document.createElement('label');
    row.className = 'aura-row';
    row.style.cssText = 'display:flex;gap:6px;align-items:center';
    row.appendChild(Object.assign(document.createElement('span'), { textContent: item.label || item.key }));
    let input;
    if (item.type === 'select') {
      input = document.createElement('select');
      for (const o of item.options || []) input.appendChild(Object.assign(document.createElement('option'), { value: o, textContent: o }));
      input.value = item.default;
    } else {
      input = document.createElement('input');
      input.type = item.type === 'toggle' ? 'checkbox' : item.type === 'number' ? 'number' : 'range';
      if (input.type === 'checkbox') input.checked = !!item.default;
      else Object.assign(input, { min: item.min ?? 0, max: item.max ?? 1, step: item.step ?? 'any', value: item.default });
    }
    input.name = item.key;
    const read = () => input.type === 'checkbox' ? input.checked : item.type === 'select' ? input.value : Number(input.value);
    input.addEventListener('input', () => {
      values[item.key] = read();
      for (const fn of listeners) fn(values, item.key, values[item.key]);
    });
    row.appendChild(input);
    box.appendChild(row);
  }
  document.body.appendChild(box);
  return { values, element: box, onChange(fn) { listeners.push(fn); return () => listeners.splice(listeners.indexOf(fn), 1); } };
}

// A frames-per-second readout in a corner of the page.
export function fpsMeter(opts = {}) {
  const el = document.createElement('div');
  el.className = 'aura-fps';
  el.style.cssText = `position:fixed;${opts.position === 'bottom-left' ? 'left:12px;bottom:12px' : 'right:12px;bottom:12px'};color:#9f9;font:11px monospace`;
  document.body.appendChild(el);
  let frames = 0, since = performance.now();
  (function tick(now) {
    frames++;
    if (now - since >= 500) { el.textContent = `${Math.round(frames * 1000 / (now - since))} fps`; frames = 0; since = now; }
    requestAnimationFrame(tick);
  })(since);
  return el;
}

const inputTicks = new Set();

// Named actions over the keyboard (DOM codes) and mouse buttons: held(name), and axis(name) from negative / positive keys.
export function createInput(actions) {
  const keys = new Set(), buttons = new Set();
  addEventListener('keydown', (e) => keys.add(e.code));
  addEventListener('keyup', (e) => keys.delete(e.code));
  addEventListener('blur', () => { keys.clear(); buttons.clear(); });
  addEventListener('mousedown', (e) => buttons.add(e.button));
  addEventListener('mouseup', (e) => buttons.delete(e.button));
  const any = (list) => (list || []).some((k) => keys.has(k));
  return {
    held(name) {
      const a = actions[name];
      return !!a && (any(a.keys) || (a.mouseButtons || []).some((b) => buttons.has(b)));
    },
    axis(name) {
      const a = actions[name] && actions[name].axis;
      if (!a) return 0;
      return (any(a.positive) ? 1 : 0) - (any(a.negative) ? 1 : 0); // (invert flips the mouse and gamepad: not here)
    },
    update() {},
  };
}
