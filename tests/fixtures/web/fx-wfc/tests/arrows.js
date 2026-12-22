export default async (t) => {
  await t.seconds(4);
  await t.click('#walk');
  await t.seconds(0.5);
  let s = await t.read('stats');
  const q0 = s.camYaw, y0 = s.yaw;
  await t.key('ArrowLeft', { ms: 500 });
  await t.seconds(0.2);
  s = await t.read('stats');
  t.check('arrow changes walk yaw', Math.abs(s.yaw - y0) > 0.3, `${y0} -> ${s.yaw}`);
  t.check('camera actually rotated', Math.abs(s.camYaw - q0) > 0.3, `${q0} -> ${s.camYaw}`);
  const p0 = s.camPitch;
  await t.drag({ x: 300, y: 300 }, { x: 350, y: 340 }, { steps: 8, ms: 200 });
  s = await t.read('stats');
  t.check('mouse drag pitches camera', Math.abs(s.camPitch - p0) > 0.05, `${p0} -> ${s.camPitch}`);
};
