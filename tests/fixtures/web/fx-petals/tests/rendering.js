export default async (t) => {
  await t.seconds(0.2);
  const count = t.read('petalCount');
  const fps = t.read('fps');
  t.check('default density is present', count === 4800, `petalCount=${count}`);
  t.check('animated frame loop is producing timing', typeof fps === 'number' && fps > 0, `fps=${fps}`);
};