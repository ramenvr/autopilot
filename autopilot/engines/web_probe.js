// Autopilot's probe for a three.js page (engines/web_connector.py adds it to every document before the page's own
// scripts, with Playwright's add_init_script). It finds the page's three.js scenes and renderers without any change to
// the page: three.js announces each Scene and WebGLRenderer it makes to window.__THREE_DEVTOOLS__ (an EventTarget) when
// one is there, and the probe wraps each renderer's render() to learn the camera and scene drawn last.
//
// Everything it answers is in three.js's own units and axes (y up, -z forward, the page's metres); the connector turns
// positions into the kit's frame. Object paths are the scene graph's: "/<child index>:<name or type>/...", resolved by
// the indices alone (the names only help a reader).
//
// When the page has no Slice host (a Slice opened outside Aura), a small AuraSlice stand-in keeps what it exposes
// (AuraSlice.expose) readable, and its state in memory.
//
// For a machine that draws in software (no GPU), the connector can ask the page to draw less (window.__apConfig, set by
// an init script before this one; all off by default):
//   pixelRatio: the most device pixels a CSS pixel may draw (0.5 draws a quarter of the pixels, scaled up on screen);
//   lean: shadow maps, post-processing passes and multisample antialiasing off while Autopilot plays.
// The page's real frame times are kept for the connector either way (op 'frames').
(function () {
  'use strict';
  if (window.__ap) return;
  var scenes = [];
  var renderers = [];
  var drawn = { scene: null, camera: null, at: 0 };
  var exposed = {};
  var last = {}; // uuid -> [x, y, z, seconds]: for velocities
  var errors = [];

  var cfg = window.__apConfig || {};
  var realNow = performance.now.bind(performance);
  var nativeRaf = window.requestAnimationFrame.bind(window);
  var frame = 0; // animation frames since the page started (a render() in the same frame has the same number)
  var frameLog = [], lastFrameReal = -1, lastNativeTs = -1;
  function frameStart(ts) {
    // (every animation-frame callback of one frame gets the same native timestamp: the first one seen starts the frame)
    if (ts === lastNativeTs) return;
    lastNativeTs = ts;
    frame++;
    var n = realNow();
    if (lastFrameReal >= 0 && frameLog.length < 100000) frameLog.push(Math.round((n - lastFrameReal) * 100) / 100);
    lastFrameReal = n;
  }
  (function count(ts) { if (ts !== undefined) frameStart(ts); nativeRaf(count); })();
  var lean = { shadows_off: 0, passes_skipped: 0, to_screen: 0, saw_pass: false };
  if (cfg.lean) {
    try {
      var getContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (type, attrs) {
        if (/^(webgl2?|experimental-webgl)$/.test(String(type))) attrs = Object.assign({}, attrs || {}, { antialias: false });
        return getContext.call(this, type, attrs);
      };
    } catch (e) {}
  }
  function addScene(s) { if (s && s.isScene && scenes.indexOf(s) < 0) scenes.push(s); }
  function wrapRenderer(r) {
    if (!r || renderers.indexOf(r) >= 0 || typeof r.render !== 'function') return;
    renderers.push(r);
    if (cfg.pixelRatio > 0 && typeof r.setPixelRatio === 'function') {
      var setPixelRatio = r.setPixelRatio;
      r.setPixelRatio = function (v) { return setPixelRatio.call(this, Math.min(Number(v) || 1, cfg.pixelRatio)); };
      r.setPixelRatio(r.getPixelRatio ? r.getPixelRatio() : 1);
    }
    var render = r.render, depth = 0;
    r.render = function (scene, camera) {
      if (cfg.lean && depth === 0) {
        if (this.shadowMap && this.shadowMap.enabled) { this.shadowMap.enabled = false; lean.shadows_off++; }
        // a post-processing pass draws a full-screen quad (a lone mesh, not a Scene) with an orthographic camera: skipped,
        // and from then on the scene a composer draws into its buffer goes straight to the screen
        if (scene && !scene.isScene && camera && camera.isOrthographicCamera) { lean.saw_pass = true; lean.passes_skipped++; return; }
        var target = lean.saw_pass && this.getRenderTarget ? this.getRenderTarget() : null;
        if (target && scene && scene.isScene && camera && camera.isPerspectiveCamera) {
          this.setRenderTarget(null);
          lean.to_screen++;
          try { return r.render.call(this, scene, camera); } finally { this.setRenderTarget(target); }
        }
      }
      // The scene and camera the page is seen through: the last Scene drawn in a frame, except that a scene drawn with
      // a perspective camera isn't replaced by a later one drawn with another kind in the same frame (a HUD). A
      // render() of something that isn't a Scene (a post-processing pass's full-screen quad) changes neither, and nor
      // does a render() inside a render() (a mirror's or water's virtual camera, from an object's onBeforeRender).
      if (depth === 0 && scene && scene.isScene && camera && camera.isCamera) {
        addScene(scene);
        var keep = drawn.frame === frame && drawn.camera && drawn.camera.isPerspectiveCamera && !camera.isPerspectiveCamera;
        if (!keep) { drawn.scene = scene; drawn.camera = camera; drawn.frame = frame; }
      }
      drawn.at = performance.now();
      depth++;
      try { return render.apply(this, arguments); } finally { depth--; }
    };
  }
  var hook = window.__THREE_DEVTOOLS__;
  if (!hook || typeof hook.addEventListener !== 'function') {
    hook = new EventTarget();
    try { Object.defineProperty(window, '__THREE_DEVTOOLS__', { value: hook, configurable: true, writable: true }); }
    catch (e) { window.__THREE_DEVTOOLS__ = hook; }
  }
  hook.addEventListener('observe', function (e) {
    var o = e.detail;
    if (!o) return;
    if (o.isScene) addScene(o);
    else if (o.domElement && typeof o.render === 'function') wrapRenderer(o);
  });

  // -- the Slice host stand-in -----------------------------------------------------------------------------------
  if (!window.AuraSlice) {
    var store = new Map();
    window.AuraSlice = {
      expose: function (name, fn) { exposed[String(name)] = fn; },
      state: {
        get: function (k) { return Promise.resolve(store.get(k)); },
        set: function (k, v) { store.set(k, v); return Promise.resolve(); },
      },
      ready: function () { return Promise.resolve(); },
      registerScene: function (o) { if (o) { addScene(o.scene); wrapRenderer(o.renderer); } return function () {}; },
      registerFlush: function () { return function () {}; },
      registerInput: function () { return function () {}; },
      __autopilot: true,
    };
  }

  // -- pointer lock stand-in (a headless browser has no cursor to lock) ------------------------------------------
  var locked = null;
  try {
    Element.prototype.requestPointerLock = function () {
      locked = this;
      setTimeout(function () { document.dispatchEvent(new Event('pointerlockchange')); }, 0);
      return Promise.resolve();
    };
    Object.defineProperty(Document.prototype, 'pointerLockElement', { get: function () { return locked; }, configurable: true });
    Document.prototype.exitPointerLock = function () {
      if (!locked) return;
      locked = null;
      setTimeout(function () { document.dispatchEvent(new Event('pointerlockchange')); }, 0);
    };
  } catch (e) {}

  window.addEventListener('error', function (e) { errors.push(String(e.message || e)); });

  // -- moves the page doesn't feel: the connector takes the pointer back to the middle between two mouse moves (a
  // long turn would leave the page), and the page must not see that jump as a move. Added before the page's scripts,
  // this window listener runs first, in the capture phase, and stops each such event.
  var swallow = false;
  ['mousemove', 'pointermove', 'pointerrawupdate'].forEach(function (type) {
    window.addEventListener(type, function (e) { if (swallow) e.stopImmediatePropagation(); }, true);
  });

  // -- the scene graph -------------------------------------------------------------------------------------------
  function scene() { return drawn.scene || scenes[scenes.length - 1] || null; }
  function seg(o, i) { return i + ':' + (o.name || o.type || 'Object3D').replace(/[\/:]/g, '_'); }
  function pathOf(o) {
    var parts = [];
    var s = scene();
    while (o && o !== s && o.parent) { parts.unshift(seg(o, o.parent.children.indexOf(o))); o = o.parent; }
    return o === s ? '/' + parts.join('/') : null;
  }
  function resolve(path) {
    // each part is "<child index>:<name or type>"; a part whose child is now another object (the one there left the
    // scene) resolves to nothing, never to its neighbour. A part without ":" goes by the index alone.
    var o = scene();
    if (!o) return null;
    var parts = String(path || '').split('/').filter(Boolean);
    for (var i = 0; i < parts.length && o; i++) {
      var k = parseInt(parts[i], 10), c = o.children[k];
      if (c && parts[i].indexOf(':') >= 0 && seg(c, k) !== parts[i]) return null;
      o = c;
    }
    return o || null;
  }
  function v3(v) { return v ? { x: v.x, y: v.y, z: v.z } : null; }
  function THREE() { var s = scene(); return s ? s.constructor : null; }
  function worldPos(o) {
    o.updateWorldMatrix(true, false);
    var e = o.matrixWorld.elements;
    return { x: e[12], y: e[13], z: e[14] };
  }
  function box(o) {
    // (Box3 is not reachable from the page's three.js through the scene alone: the box is put together from the
    // geometries' own bounding boxes, in world space, corners transformed by each mesh's matrixWorld)
    var min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity], any = false;
    o.updateWorldMatrix(true, true);
    o.traverseVisible(function (c) {
      var g = c.geometry;
      if (!g || !c.isMesh && !c.isPoints && !c.isLine && !c.isSprite) return;
      if (!g.boundingBox && typeof g.computeBoundingBox === 'function') { try { g.computeBoundingBox(); } catch (e) { return; } }
      var b = g.boundingBox;
      if (!b || !isFinite(b.min.x)) return;
      var m = c.matrixWorld.elements;
      for (var k = 0; k < 8; k++) {
        var x = k & 1 ? b.max.x : b.min.x, y = k & 2 ? b.max.y : b.min.y, z = k & 4 ? b.max.z : b.min.z;
        var w = [m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14]];
        for (var a = 0; a < 3; a++) { if (w[a] < min[a]) min[a] = w[a]; if (w[a] > max[a]) max[a] = w[a]; }
        any = true;
      }
    });
    if (!any) return null;
    return { center: { x: (min[0] + max[0]) / 2, y: (min[1] + max[1]) / 2, z: (min[2] + max[2]) / 2 },
             size: { x: max[0] - min[0], y: max[1] - min[1], z: max[2] - min[2] } };
  }
  function euler(o) {
    // world yaw / pitch / roll (radians) from the world matrix, YXZ order (three.js's own convention for a camera)
    var e = o.matrixWorld.elements;
    var sx = Math.hypot(e[0], e[1], e[2]) || 1, sy = Math.hypot(e[4], e[5], e[6]) || 1, sz = Math.hypot(e[8], e[9], e[10]) || 1;
    var m13 = e[8] / sz, m23 = e[9] / sz, m33 = e[10] / sz, m21 = e[1] / sx, m22 = e[5] / sy;
    var x = Math.asin(-Math.max(-1, Math.min(1, m23)));
    var y = Math.abs(m23) < 0.9999999 ? Math.atan2(m13, m33) : Math.atan2(-e[2] / sx, e[0] / sx);
    var z = Math.abs(m23) < 0.9999999 ? Math.atan2(m21, m22) : 0;
    return { x: x, y: y, z: z };
  }
  function isThing(o, s) {
    if (o.isLight || o.isCamera) return !!o.name;
    return o.parent === s || !!o.name;
  }
  function things(limit) {
    var s = scene(), out = [];
    if (!s) return out;
    s.traverse(function (o) {
      if (o === s || out.length >= limit) return;
      if (isThing(o, s)) out.push(o);
    });
    return out;
  }
  function classOk(o, cls) {
    if (!cls) return true;
    return o.type === cls || o.constructor && o.constructor.name === cls || o['is' + cls] === true;
  }
  function camera() {
    if (drawn.camera) return drawn.camera;
    var s = scene(), found = null;
    if (s) s.traverse(function (o) { if (!found && o.isCamera) found = o; });
    return found;
  }
  function viewport() {
    var r = renderers[renderers.length - 1];
    var el = r && r.domElement;
    if (el && el.getBoundingClientRect) {
      var b = el.getBoundingClientRect();
      if (b.width > 0) return { left: b.left, top: b.top, width: b.width, height: b.height };
    }
    return { left: 0, top: 0, width: innerWidth, height: innerHeight };
  }
  function project(p) {
    // a world point -> NDC (x right, y up, -1..1) and the distance along the view, with the camera's matrices
    var c = camera();
    if (!c) return null;
    c.updateMatrixWorld();
    var w = c.matrixWorldInverse.elements, q = c.projectionMatrix.elements;
    var x = w[0] * p.x + w[4] * p.y + w[8] * p.z + w[12];
    var y = w[1] * p.x + w[5] * p.y + w[9] * p.z + w[13];
    var z = w[2] * p.x + w[6] * p.y + w[10] * p.z + w[14];
    var cx = q[0] * x + q[4] * y + q[8] * z + q[12];
    var cy = q[1] * x + q[5] * y + q[9] * z + q[13];
    var cw = q[3] * x + q[7] * y + q[11] * z + q[15];
    if (!cw) return null;
    return { x: cx / cw, y: cy / cw, front: z < 0, depth: -z };
  }
  function pixel(ndc) {
    var v = viewport();
    return { x: v.left + (ndc.x + 1) / 2 * v.width, y: v.top + (1 - ndc.y) / 2 * v.height };
  }
  function jsonSafe(v, depth) {
    depth = depth || 0;
    if (v === null || v === undefined) return null;
    var t = typeof v;
    if (t === 'number') return isFinite(v) ? v : String(v);
    if (t === 'string' || t === 'boolean') return v;
    if (t === 'function') return '[function]';
    if (depth > 4) return '[...]';
    if (v.isVector3 || v.isEuler) return { x: v.x, y: v.y, z: v.z };
    if (v.isVector2) return { x: v.x, y: v.y };
    if (v.isColor) return '#' + v.getHexString();
    if (v.isObject3D) return { object: pathOf(v), type: v.type, name: v.name };
    if (Array.isArray(v)) return v.slice(0, 200).map(function (x) { return jsonSafe(x, depth + 1); });
    if (v instanceof Map) { var m = {}; v.forEach(function (x, k) { m[String(k)] = jsonSafe(x, depth + 1); }); return m; }
    if (t === 'object') {
      var out = {}, n = 0;
      for (var k in v) { if (n++ > 200) break; try { out[k] = jsonSafe(v[k], depth + 1); } catch (e) { out[k] = '[unreadable]'; } }
      return out;
    }
    return String(v);
  }

  // -- the page's own interface (HTML over the canvas) -------------------------------------------------------------
  function shown(el) {
    if (!el.getClientRects().length) return false;
    var s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0.02;
  }
  function cssPath(el) {
    if (el.id) return '#' + CSS.escape(el.id);
    var parts = [];
    while (el && el.nodeType === 1 && el !== document.body) {
      if (el.id) { parts.unshift('#' + CSS.escape(el.id)); break; }
      var i = 1, sib = el;
      while ((sib = sib.previousElementSibling)) if (sib.tagName === el.tagName) i++;
      parts.unshift(el.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
      el = el.parentElement;
    }
    return (parts[0] && parts[0][0] === '#' ? '' : 'body > ') + parts.join(' > ');
  }
  function texts() {
    var out = {}, n = 0;
    var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    var node;
    while ((node = walker.nextNode()) && n < 300) {
      var t = node.nodeValue.replace(/\s+/g, ' ').trim();
      if (!t || !node.parentElement || node.parentElement.closest('script,style') || !shown(node.parentElement)) continue;
      var key = cssPath(node.parentElement);
      out[key] = out[key] ? out[key] + ' ' + t : t;
      n++;
    }
    return out;
  }
  function controls() {
    var out = [];
    var els = document.querySelectorAll('button, a[href], input, select, textarea, [role=button], [onclick], [data-action], summary');
    for (var i = 0; i < els.length && out.length < 200; i++) {
      var el = els[i];
      if (!shown(el)) continue;
      var r = el.getBoundingClientRect();
      var tag = el.tagName.toLowerCase(), type = (el.getAttribute('type') || '').toLowerCase();
      var kind = tag === 'input' ? (type === 'range' ? 'slider' : type === 'checkbox' ? 'checkbox' : type === 'button' || type === 'submit' ? 'button' : 'text_input') :
        tag === 'select' ? 'select' : tag === 'textarea' ? 'text_input' : 'button';
      var label = (el.getAttribute('aria-label') || (tag === 'input' || tag === 'select' ? '' : el.innerText) || el.title || '').replace(/\s+/g, ' ').trim().slice(0, 120);
      if (!label && el.id) { var l = document.querySelector('label[for="' + el.id + '"]'); if (l) label = l.innerText.trim(); }
      if (!label && el.closest('label')) label = el.closest('label').innerText.replace(/\s+/g, ' ').trim().slice(0, 120);
      if (!label && el.closest('.aura-row')) label = el.closest('.aura-row').innerText.replace(/\s+/g, ' ').trim().slice(0, 120);
      if (!label) label = String(el.value || '').slice(0, 120);
      var item = { id: cssPath(el), kind: kind, name: el.name || el.id || '', label: label, enabled: !el.disabled,
                   x: r.left + r.width / 2, y: r.top + r.height / 2 };
      if (kind !== 'button') item.value = el.type === 'checkbox' ? el.checked : el.value;
      if (kind === 'slider') { item.min = +el.min; item.max = +el.max; item.step = el.step; }
      out.push(item);
    }
    return out;
  }

  // -- the ops ---------------------------------------------------------------------------------------------------
  var ops = {
    context: function () {
      var c = camera(), s = scene();
      return { title: document.title, url: location.href, scenes: scenes.length, renderers: renderers.length,
               drawn: !!drawn.scene, objects: s ? things(100000).length : 0, camera: c ? pathOf(c) || c.type : null,
               exposed: Object.keys(exposed), errors: errors.slice(-20), viewport: viewport(), t: performance.now() / 1000,
               revision: (window.__THREE__ || null) };
    },
    find: function (a) {
      var s = scene(), out = [], limit = a.limit || 2000;
      if (!s) return { objects: [] };
      var name = a.name ? String(a.name).toLowerCase() : null;
      var pool = a.things ? things(limit) : [];
      if (!a.things) s.traverse(function (o) { if (o !== s) pool.push(o); });
      for (var i = 0; i < pool.length && out.length < limit; i++) {
        var o = pool[i];
        if (!classOk(o, a['class'])) continue;
        if (name && (o.name || '').toLowerCase().indexOf(name) < 0) continue;
        out.push(pathOf(o));
      }
      return { objects: out };
    },
    transforms: function (a) {
      var out = {}, now = performance.now() / 1000;
      (a.objects || []).forEach(function (p) {
        var o = resolve(p);
        if (!o) { out[p] = null; return; }
        var at = worldPos(o), b = a.visual !== false ? box(o) : null, prev = last[o.uuid], vel = { x: 0, y: 0, z: 0 };
        if (prev && now - prev[3] > 1e-3 && now - prev[3] < 5) {
          var dt = now - prev[3];
          vel = { x: (at.x - prev[0]) / dt, y: (at.y - prev[1]) / dt, z: (at.z - prev[2]) / dt };
        }
        last[o.uuid] = [at.x, at.y, at.z, now];
        out[p] = { location: at, rotation: euler(o), velocity: vel, center: b ? b.center : at, size: b ? b.size : { x: 0, y: 0, z: 0 },
                   active: o.visible, type: o.type, name: o.name };
      });
      return { objects: out };
    },
    pose: function () {
      var c = camera();
      if (!c) return { at: null };
      var at = worldPos(c), e = c.matrixWorld.elements;
      var look = { x: -e[8], y: -e[9], z: -e[10] };
      var n = Math.hypot(look.x, look.y, look.z) || 1;
      return { at: at, look: { x: look.x / n, y: look.y / n, z: look.z / n }, camera: pathOf(c) || c.type };
    },
    view: function (a) {
      var c = camera(), s = scene();
      if (!c || !s) return { visible: [], camera: null };
      var eye = worldPos(c), maxCount = a.max_count || 32, maxDist = a.max_distance || 1e9, only = a.only || null;
      var vis = [];
      things(5000).forEach(function (o) {
        if (o.isLight || o.isCamera || !o.visible) return;
        var path = pathOf(o), name = o.name || o.type;
        if (only && only.indexOf(name) < 0 && only.indexOf(path) < 0) return;
        var b = box(o);
        if (!b) return;
        var p = project(b.center);
        if (!p || !p.front || Math.abs(p.x) > 1 || Math.abs(p.y) > 1) return;
        var d = Math.hypot(b.center.x - eye.x, b.center.y - eye.y, b.center.z - eye.z);
        if (d > maxDist) return;
        vis.push({ name: name, path: path, 'class': o.type, center: b.center, size: b.size, distance: d,
                   screen_x: p.x, screen_y: p.y, crosshair_on: Math.abs(p.x) < 0.05 && Math.abs(p.y) < 0.05 });
      });
      vis.sort(function (x, y) { return x.distance - y.distance; });
      var vp = viewport(), e = c.matrixWorld.elements;
      var vfov = c.isPerspectiveCamera ? c.fov : null;
      var hfov = vfov ? 2 * Math.atan(Math.tan(vfov * Math.PI / 360) * (vp.width / vp.height)) * 180 / Math.PI : null;
      return { visible: vis.slice(0, maxCount), body: {},
               camera: { fov: hfov, location: eye, look: { x: -e[8], y: -e[9], z: -e[10] }, viewport: { x: vp.width, y: vp.height } },
               omitted: ['occlusion (no raycasts: every thing in front of the camera and inside its view counts)', 'sonar'] };
    },
    point: function (a) {
      var target = a.world;
      if (a.object) { var o = resolve(a.object); if (!o) throw new Error('point: no object ' + a.object); var b = box(o); target = b ? b.center : worldPos(o); }
      var p = project(target);
      if (!p) return { x: innerWidth / 2, y: innerHeight / 2, on_screen: false };
      var px = pixel(p);
      return { x: px.x, y: px.y, on_screen: p.front && Math.abs(p.x) <= 1 && Math.abs(p.y) <= 1, viewport: { x: innerWidth, y: innerHeight } };
    },
    screen: function () { return { texts: texts() }; },
    ui: function () { return { elements: controls() }; },
    describe: function (a) {
      if (a.path === 'slice') return { 'class': 'AuraSlice', properties: Object.keys(exposed), functions: [] };
      var o = resolve(a.path);
      if (!o) throw new Error('describe: no object ' + a.path);
      var props = Object.keys(o).filter(function (k) { return k[0] !== '_' && typeof o[k] !== 'function'; });
      return { 'class': o.type, name: o.name, properties: props, userData: jsonSafe(o.userData),
               children: o.children.map(function (c, i) { return seg(c, i); }).slice(0, 100) };
    },
    get: function (a) {
      if (a.path === 'slice') {
        if (!a.prop) { var all = {}; for (var k in exposed) { try { all[k] = jsonSafe(exposed[k]()); } catch (e) { all[k] = 'error: ' + e.message; } } return { value: all }; }
        if (!(a.prop in exposed)) throw new Error('the Slice exposes no ' + a.prop + ' (it exposes: ' + Object.keys(exposed).join(', ') + ')');
        return { value: jsonSafe(exposed[a.prop]()) };
      }
      var o = resolve(a.path);
      if (!o) throw new Error('get: no object ' + a.path);
      if (!a.prop) {
        return { value: { name: o.name, type: o.type, visible: o.visible, position: v3(o.position), rotation: v3(o.rotation),
                          scale: v3(o.scale), world_position: worldPos(o), userData: jsonSafe(o.userData), children: o.children.length } };
      }
      var cur = o, parts = String(a.prop).split('.');
      for (var i = 0; i < parts.length && cur != null; i++) cur = cur[parts[i]];
      return { value: jsonSafe(cur) };
    },
    set: function (a) {
      var o = resolve(a.path);
      if (!o) throw new Error('set: no object ' + a.path);
      var parts = String(a.prop).split('.'), cur = o;
      for (var i = 0; i < parts.length - 1; i++) cur = cur[parts[i]];
      var key = parts[parts.length - 1], v = a.value;
      if (cur[key] && typeof cur[key].set === 'function' && v && typeof v === 'object') cur[key].set(v.x, v.y, v.z);
      else cur[key] = v;
      return {};
    },
    swallow_moves: function () { swallow = true; return {}; },
    feel_moves: function () { swallow = false; return {}; },
    frames: function () {
      // the page's real frame times since the last call (ms between frames), and its clock (seconds)
      return { real: realNow() / 1000, intervals: frameLog.splice(0, frameLog.length),
               pixel_ratio: renderers.length && renderers[0].getPixelRatio ? renderers[0].getPixelRatio() : null,
               lean: cfg.lean ? { shadows_off: lean.shadows_off, passes_skipped: lean.passes_skipped, to_screen: lean.to_screen } : null };
    },
    eval: function (a) {
      // (a promise that never settles would hold the connector's one browser thread: it gets timeout_ms, then fails)
      var r = (0, eval)(String(a.code)), ms = a.timeout_ms || 10000, timer;
      var late = new Promise(function (_, reject) {
        timer = setTimeout(function () { reject(new Error("eval: the answer didn't settle in " + ms / 1000 + ' s')); }, ms);
      });
      return Promise.race([Promise.resolve(r), late]).then(function (v) { clearTimeout(timer); return { value: jsonSafe(v) }; },
        function (e) { clearTimeout(timer); throw e; });
    },
  };

  window.__ap = {
    op: function (name, args) {
      var fn = ops[name];
      if (!fn) throw new Error('probe: unknown op ' + name);
      return fn(args || {});
    },
  };
})();
