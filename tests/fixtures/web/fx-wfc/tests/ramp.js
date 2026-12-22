export default async (t) => {
  await t.seconds(1);
  const r = await t.read('rampProbe');
  t.log(JSON.stringify(r));
  t.check('a ramp exists', !!r);
  if (!r) return;
  t.check('ramp starts at floor', Math.abs(r.low - r.flat) < 0.01);
  t.check('ramp mid is halfway', r.mid > r.flat + 0.8 && r.mid < r.next - 0.8, String(r.mid));
  t.check('ramp tops out at next level floor', Math.abs(r.top - r.next) < 0.01);
};
