export default async (t) => {
  await t.seconds(5);
  await t.click('#walk');
  await t.seconds(0.3);
  let s = await t.read('stats');
  t.check('walk mode', s.mode === 'walk');
  const y0 = s.yaw;
  await t.drag({ x: 300, y: 300 }, { x: 400, y: 300 }, { steps: 8, ms: 200 });
  s = await t.read('stats');
  t.check('mouse look turns', Math.abs(s.yaw - y0) > 0.1, `${y0} -> ${s.yaw}`);
  const x0 = s.x, z0 = s.z;
  for (const k of ['KeyW', 'KeyD', 'KeyS', 'KeyA']) await t.key(k, { ms: 600 });
  s = await t.read('stats');
  t.log('after wasd', s.x - x0, s.z - z0);
  await t.key('KeyW', { ms: 1000 });
  const s2 = await t.read('stats');
  t.check('W moves', Math.hypot(s2.x - s.x, s2.z - s.z) > 0.2 || Math.hypot(s.x - x0, s.z - z0) > 0.2, JSON.stringify([s, s2]));
};
