export default async (t) => {
  const beforeSpeed = t.read('speed');
  t.check('telemetry is exposed', typeof beforeSpeed === 'number', `speed=${beforeSpeed}`);
  const startDepth = t.read('depth');
  await t.key('KeyW', { ms: 700 });
  const movingSpeed = t.read('speed');
  t.check('forward thrust creates momentum', movingSpeed > 0.15, `speed=${movingSpeed}`);
  await t.wait(350);
  const coastSpeed = t.read('speed');
  t.check('release coasts instead of stopping instantly', coastSpeed > 0.02 && coastSpeed < movingSpeed + 0.1, `moving=${movingSpeed}, coast=${coastSpeed}`);

  const levelRoll = t.read('roll');
  const headingBeforeYaw = t.read('heading');
  await t.key('KeyD', { ms: 300 });
  const yawOnlyRoll = t.read('roll');
  const headingAfterYaw = t.read('heading');
  t.check('pure yaw does not induce roll', Math.abs(yawOnlyRoll - levelRoll) < 0.5 && Math.abs(headingAfterYaw - headingBeforeYaw) > 0.2, `roll=${yawOnlyRoll}, heading=${headingAfterYaw}`);

  await t.key('ArrowUp', { ms: 300 });
  await t.key('KeyD', { ms: 300 });
  const attitude = t.read('pitch');
  const heading = t.read('heading');
  t.check('pitch and yaw compose', Math.abs(attitude) > 0.2 && Math.abs(heading) > 0.2, `pitch=${attitude}, heading=${heading}`);

  await t.key('KeyR', { ms: 500 });
  const changedDepth = t.read('depth');
  const buoyancy = t.read('buoyancy');
  t.check('ballast changes buoyancy independently', buoyancy > 0.05 && Math.abs(changedDepth - startDepth) > 0.001, `buoyancy=${buoyancy}, depth=${changedDepth}`);
};
