// Tile set + adjacency rules. Sockets order: N, E, S, W, Up, Down.
// Horizontal 'o' = walkable opening, 'v' (vertical) = ramp up/down (ramp starts at the first 'o' side). Any other socket name is free.
export const DEFAULT_TILES = [
  { name: 'solid', sockets: ['s','s','s','s','f','f'], weight: 3, rotate: false },
  { name: 'closed room', sockets: ['w','w','w','w','f','f'], weight: 0.1, rotate: false },
  { name: 'dead end', sockets: ['o','w','w','w','f','f'], weight: 0.4, rotate: true },
  { name: 'straight', sockets: ['o','w','o','w','f','f'], weight: 2, rotate: true },
  { name: 'corner', sockets: ['o','o','w','w','f','f'], weight: 1.5, rotate: true },
  { name: 'tee', sockets: ['o','o','o','w','f','f'], weight: 0.8, rotate: true },
  { name: 'cross', sockets: ['o','o','o','o','f','f'], weight: 0.7, rotate: false },
  { name: 'hall', sockets: ['o','o','o','o','f','f'], weight: 1.5, rotate: false, deco: 'pillar' },
  { name: 'stair base', sockets: ['o','w','w','w','v','f'], weight: 0.35, rotate: true },
  { name: 'stair base hall', sockets: ['o','o','o','o','v','f'], weight: 0.2, rotate: false },
  { name: 'stair top', sockets: ['o','w','w','w','f','v'], weight: 0.35, rotate: true },
  { name: 'stair top hall', sockets: ['o','o','o','o','f','v'], weight: 0.15, rotate: false },
];

export const DEFAULT_RULES = `// One compatible socket pair per line (order does not matter).
// "edge X" = socket X may face the outside of the grid.
w w
w s
s s
o o
f f
f s
v v
edge w
edge s
edge f`;

export function compile(tilesText, rulesText) {
  let raw;
  try { raw = JSON.parse(tilesText); } catch (e) { return { error: 'Tiles JSON: ' + e.message }; }
  if (!Array.isArray(raw) || !raw.length) return { error: 'Tiles must be a non-empty JSON array' };
  const tiles = []; const seen = new Set();
  for (let i = 0; i < raw.length; i++) {
    const r = raw[i];
    if (!r || !Array.isArray(r.sockets) || r.sockets.length !== 6 || r.sockets.some(s => typeof s !== 'string' || !s))
      return { error: `Tile #${i + 1}: "sockets" needs 6 names [N,E,S,W,Up,Down]` };
    const weight = r.weight === undefined ? 1 : Number(r.weight);
    if (!(weight > 0)) return { error: `Tile #${i + 1}: weight must be > 0` };
    const rots = r.rotate ? 4 : 1;
    for (let k = 0; k < rots; k++) {
      const s = r.sockets.slice();
      for (let j = 0; j < 4; j++) s[(j + k) % 4] = r.sockets[j];
      const key = s.join(',') + '|' + (r.deco || '');
      if (seen.has(key)) continue;
      seen.add(key);
      tiles.push({ name: String(r.name || 'tile' + i), base: i, rot: k, sockets: s, weight, deco: r.deco || '', key });
    }
  }
  if (tiles.length > 120) return { error: 'Too many tile variants (max 120)' };
  const pairs = new Set(); const edge = new Set();
  for (const line of String(rulesText).split('\n')) {
    const l = line.replace(/\/\/.*/, '').trim();
    if (!l) continue;
    const parts = l.split(/[\s,\-]+/).filter(Boolean);
    if (parts.length !== 2) return { error: 'Rule needs two names: "' + l + '"' };
    if (parts[0] === 'edge') edge.add(parts[1]);
    else { pairs.add(parts[0] + '|' + parts[1]); pairs.add(parts[1] + '|' + parts[0]); }
  }
  return { tiles, ok: (a, b) => pairs.has(a + '|' + b), edgeOk: s => edge.has(s) };
}
