// 3D Wave Function Collapse on a W x D x L grid. Directions: 0 N(-z) 1 E(+x) 2 S(+z) 3 W(-x) 4 Up(+y) 5 Down(-y)
export const DX = [0, 1, 0, -1, 0, 0];
export const DZ = [-1, 0, 1, 0, 0, 0];
export const DY = [0, 0, 0, 0, 1, -1];
export const OPP = [2, 3, 0, 1, 5, 4];

function mulberry32(a) {
  return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}

export function generate({ W, D, L, seed, tiles, ok, edgeOk, solidScale = 1, maxAttempts = 80 }) {
  const T = tiles.length, N = W * D * L;
  const compat = [];
  for (let d = 0; d < 6; d++) compat.push(tiles.map(a => {
    const row = new Uint8Array(T);
    tiles.forEach((b, j) => { row[j] = ok(a.sockets[d], b.sockets[OPP[d]]) ? 1 : 0; });
    return row;
  }));
  const wts = tiles.map(t => Math.max(1e-4, t.weight * (t.name === 'solid' ? solidScale : 1)));
  const wlog = wts.map(w => w * Math.log(w));
  const nb = new Int32Array(N * 6).fill(-1);
  for (let y = 0; y < L; y++) for (let z = 0; z < D; z++) for (let x = 0; x < W; x++) {
    const c = (y * D + z) * W + x;
    for (let d = 0; d < 6; d++) {
      const nx = x + DX[d], ny = y + DY[d], nz = z + DZ[d];
      if (nx >= 0 && nx < W && ny >= 0 && ny < L && nz >= 0 && nz < D) nb[c * 6 + d] = (ny * D + nz) * W + nx;
    }
  }
  const mask = new Uint8Array(T);

  function attempt(attemptSeed) {
    const rng = mulberry32(attemptSeed);
    const poss = new Uint8Array(N * T).fill(1);
    const cnt = new Uint8Array(N).fill(T);
    const stepOf = new Int32Array(N).fill(-1);
    const snaps = [];
    const stack = [];
    for (let c = 0; c < N; c++) for (let d = 0; d < 6; d++) if (nb[c * 6 + d] < 0) {
      for (let t = 0; t < T; t++) if (poss[c * T + t] && !edgeOk(tiles[t].sockets[d])) { poss[c * T + t] = 0; cnt[c]--; }
      if (cnt[c] === 0) return null;
    }
    for (let c = 0; c < N; c++) stack.push(c);
    function propagate() {
      while (stack.length) {
        const c = stack.pop();
        for (let d = 0; d < 6; d++) {
          const n = nb[c * 6 + d]; if (n < 0) continue;
          mask.fill(0);
          for (let s = 0; s < T; s++) if (poss[c * T + s]) { const row = compat[d][s]; for (let b = 0; b < T; b++) mask[b] |= row[b]; }
          let changed = false;
          for (let b = 0; b < T; b++) if (poss[n * T + b] && !mask[b]) { poss[n * T + b] = 0; cnt[n]--; changed = true; }
          if (cnt[n] === 0) return false;
          if (changed) stack.push(n);
        }
      }
      return true;
    }
    function mark(step) {
      for (let c = 0; c < N; c++) if (cnt[c] === 1 && stepOf[c] < 0) stepOf[c] = step;
      snaps.push(cnt.slice());
    }
    if (!propagate()) return null;
    mark(0);
    let step = 0;
    for (;;) {
      let best = -1, bh = Infinity;
      for (let c = 0; c < N; c++) {
        if (cnt[c] < 2) continue;
        let sw = 0, swl = 0;
        for (let t = 0; t < T; t++) if (poss[c * T + t]) { sw += wts[t]; swl += wlog[t]; }
        const h = Math.log(sw) - swl / sw + rng() * 1e-3;
        if (h < bh) { bh = h; best = c; }
      }
      if (best < 0) break;
      let sw = 0;
      for (let t = 0; t < T; t++) if (poss[best * T + t]) sw += wts[t];
      let r = rng() * sw, pick = -1;
      for (let t = 0; t < T; t++) if (poss[best * T + t]) { pick = t; r -= wts[t]; if (r <= 0) break; }
      for (let t = 0; t < T; t++) poss[best * T + t] = t === pick ? 1 : 0;
      cnt[best] = 1; stack.push(best);
      if (!propagate()) return null;
      step++; mark(step);
    }
    const grid = new Int16Array(N);
    for (let c = 0; c < N; c++) for (let t = 0; t < T; t++) if (poss[c * T + t]) grid[c] = t;
    return { grid, stepOf, snaps, total: step };
  }

  for (let a = 0; a < maxAttempts; a++) {
    const r = attempt((seed >>> 0) + a * 7919);
    if (r) return { ok: true, attempts: a + 1, W, D, L, T, tiles, ...r };
  }
  return { ok: false, attempts: maxAttempts, W, D, L, T, tiles, total: 0, snaps: [], grid: new Int16Array(N), stepOf: new Int32Array(N) };
}
