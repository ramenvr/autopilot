export default async (t) => {
  let s = await t.read('stats');
  t.check('generated ok', s.ok && s.total > 50, JSON.stringify(s));
  await t.seconds(6);
  s = await t.read('stats');
  t.check('playback finished', s.playStep >= s.total, `${s.playStep}/${s.total}`);
  const lv = await t.read('levelsUsed');
  t.log('levels with stairs up', lv);
  await t.click('#walk');
  await t.seconds(0.3);
  s = await t.read('stats');
  t.check('walk mode', s.mode === 'walk');
  const x0 = s.x, z0 = s.z, y0 = s.yaw;
  // try each direction: turn and walk
  await t.key('ArrowLeft', { ms: 400 });
  await t.key('KeyW', { ms: 1500 });
  const s2 = await t.read('stats');
  t.check('moved or turned', Math.hypot(s2.x - x0, s2.z - z0) > 0.3 && Math.abs(s2.yaw - y0) > 0.2, JSON.stringify({ x0, z0, s2 }));
  await t.key('KeyF');
  await t.seconds(0.2);
  s = await t.read('stats');
  t.check('back to orbit', s.mode === 'orbit');
};
