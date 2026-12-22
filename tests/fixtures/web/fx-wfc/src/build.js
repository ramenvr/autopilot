import * as THREE from 'three';
export const CS = 4, CH = 3.2;
// Ramp footprint inside a cell, in "along" coordinates s (-2 = low end on the tile's first open side, 0.8 = top) and half width.
export const RAMP = { s0: -2, s1: 0.8, half: 0.8 };
export const dirOf = (tile) => { for (let d = 0; d < 4; d++) if (tile.sockets[d] === 'o') return d; return 0; };

export function createBuilder() {
  // Slab with a notch cut from the north edge (low end of the ramp). Shape y = -z after rotateX(-90deg).
  const slabShape = (notch) => {
    const h = CS / 2, r = RAMP.half, e = -RAMP.s1; // notch inner edge at shape y = -s1
    const s = new THREE.Shape();
    s.moveTo(-h, -h); s.lineTo(h, -h); s.lineTo(h, h);
    if (notch) { s.lineTo(r, h); s.lineTo(r, e); s.lineTo(-r, e); s.lineTo(-r, h); }
    s.lineTo(-h, h); s.closePath();
    return s;
  };
  const slab = (notch, dir, y) => new THREE.ExtrudeGeometry(slabShape(notch), { depth: 0.2, bevelEnabled: false })
    .rotateX(-Math.PI / 2).rotateY(-dir * Math.PI / 2).translate(0, y, 0);
  const wedge = (dir) => {
    const s = new THREE.Shape();
    s.moveTo(RAMP.s0, 0.2); s.lineTo(RAMP.s1, 0.2); s.lineTo(RAMP.s1, 0.2 + CH); s.closePath();
    return new THREE.ExtrudeGeometry(s, { depth: RAMP.half * 2, bevelEnabled: false })
      .translate(0, 0, -RAMP.half).rotateY(-Math.PI / 2).rotateY(-dir * Math.PI / 2);
  };
  const rails = (dir) => {
    const len = RAMP.s1 - RAMP.s0, mid = (RAMP.s0 + RAMP.s1) / 2;
    const gs = [];
    for (const sx of [-1, 1]) gs.push(new THREE.BoxGeometry(0.06, 0.9, len).translate(sx * (RAMP.half + 0.03), 0.65, mid));
    gs.forEach(g => g.rotateY(-dir * Math.PI / 2));
    return gs;
  };
  const floor = new THREE.BoxGeometry(CS, 0.2, CS).translate(0, 0.1, 0);
  const ceil = floor.clone().translate(0, CH - 0.2, 0);
  const walls = [
    new THREE.BoxGeometry(CS, CH, 0.3).translate(0, CH / 2, -CS / 2 + 0.15),
    new THREE.BoxGeometry(0.3, CH, CS).translate(CS / 2 - 0.15, CH / 2, 0),
    new THREE.BoxGeometry(CS, CH, 0.3).translate(0, CH / 2, CS / 2 - 0.15),
    new THREE.BoxGeometry(0.3, CH, CS).translate(-CS / 2 + 0.15, CH / 2, 0),
  ];
  const pillar = new THREE.CylinderGeometry(0.25, 0.25, CH, 12).translate(0, CH / 2, 0);

  const mats = new Map();
  const M = (level) => {
    if (!mats.has(level)) {
      const h = (0.58 + level * 0.09) % 1;
      const c = (s, l) => new THREE.MeshStandardMaterial({ color: new THREE.Color().setHSL(h, s, l), roughness: 0.9 });
      mats.set(level, { wall: c(0.2, 0.5), floor: c(0.22, 0.32), ceil: c(0.2, 0.26) });
    }
    return mats.get(level);
  };
  const wood = new THREE.MeshStandardMaterial({ color: '#8a6a45', roughness: 0.8 });
  const metal = new THREE.MeshStandardMaterial({ color: '#b8bcc4', roughness: 0.4, metalness: 0.5 });
  const cache = new Map();

  // below: tile one level down (its ramp passes through this cell's floor when this tile has a 'v' down socket)
  function make(tile, level, below) {
    const s = tile.sockets;
    if (!s.some(x => x === 'w' || x === 'o') && s[4] !== 'v' && s[5] !== 'v') return null;
    const m = M(level), g = new THREE.Group();
    const add = (geo, mat) => { const x = new THREE.Mesh(geo, mat); g.add(x); return x; };
    const up = s[4] === 'v', dn = s[5] === 'v' && below && below.sockets[4] === 'v';
    const dUp = dirOf(tile), dDn = dn ? dirOf(below) : 0;
    add(dn ? slab(true, dDn, 0) : floor, m.floor);
    add(up ? slab(true, dUp, CH - 0.2) : ceil, m.ceil);
    for (let d = 0; d < 4; d++) if (s[d] === 'w') add(walls[d], m.wall);
    if (tile.deco === 'pillar') add(pillar, m.wall);
    if (up) add(wedge(dUp), wood);
    if (dn) for (const r of rails(dDn)) add(r, metal);
    return g;
  }
  return {
    cell(tile, level, below) {
      const dn = tile.sockets[5] === 'v' && below && below.sockets[4] === 'v';
      const k = tile.key + '@' + level + '@' + (dn ? dirOf(below) : '-');
      if (!cache.has(k)) cache.set(k, make(tile, level, below));
      const p = cache.get(k);
      return p ? p.clone() : null;
    },
  };
}
