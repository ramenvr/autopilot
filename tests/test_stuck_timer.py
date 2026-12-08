"""walk_to's stuck check (kit/control.py, _walk_on): turning on the spot pauses its clock, never restarts it, so a
walk whose view keeps being turned away (180-degree turnarounds) still finds out it is stuck before its timeout."""

import navsim

from autopilot.kit.control import walk_to
from autopilot.kit.geom import Vec

Z = navsim.HALF_HEIGHT


class GhostWorld(navsim.World):
    """A low thing across the way that stops the body but that the sonar doesn't feel; and every `kick` seconds the
    view is knocked round by `kick_deg` (as a turnaround does), so the walker turns on the spot again and again."""

    def __init__(self, ghosts, kick=0.6, kick_deg=150.0, **kw):
        super().__init__(**kw)
        self.ghosts = [tuple(map(float, g)) for g in ghosts]
        self.casting = False
        self.kick, self.kick_deg, self.next_kick = kick, kick_deg, kick

    def _inside(self, x, y):
        if super()._inside(x, y):
            return True
        if self.casting:
            return False
        r = self.radius
        for x0, y0, x1, y1 in self.ghosts:
            nx, ny = min(max(x, x0), x1), min(max(y, y0), y1)
            if (nx - x) ** 2 + (ny - y) ** 2 < r * r:
                return True
        return False

    def _cast(self, *a, **kw):
        self.casting = True
        try:
            return super()._cast(*a, **kw)
        finally:
            self.casting = False

    def step(self):
        super().step()
        if self.kick and self.clock.t >= self.next_kick:
            self.next_kick += self.kick
            self.yaw = (self.yaw + self.kick_deg) % 360


def test_turning_back_and_forth_doesnt_restart_the_stuck_clock():
    for kick in (0.6, 0.4):
        world = GhostWorld(ghosts=[(600, -2000, 650, 2000)], kick=kick)
        res, seconds = world.run(walk_to(world.game(), Vec(1500, 0, Z), within=100, timeout=20), limit=25)
        assert res is not None and not res.ok
        assert res.why == "stuck" and seconds < 15, (kick, res.why, round(seconds, 1))


def test_without_turnarounds_the_stuck_check_is_as_before():
    world = GhostWorld(ghosts=[(600, -2000, 650, 2000)], kick=0)
    res, seconds = world.run(walk_to(world.game(), Vec(1500, 0, Z), within=100, timeout=20), limit=25)
    assert res.why == "stuck" and seconds < 12, (res.why, round(seconds, 1))
