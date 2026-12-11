"""What the game showed during a run: a recording and stills, kept with the run's data (docs/run-data.md).

The plugin captures the game's view (docs/protocol.md, "Recording, stills and usage"): `record` makes it send a `frame`
(a JPEG with the game time it shows) a few times a second while the game runs; `capture` answers one still. A plugin
whose engine can't encode a JPEG (LÖVE) sends its pictures as PNGs (`png` in place of `jpeg`): jpeg_of() makes each a
JPEG as it arrives, so everything after sees JPEGs only.

    Recorder   the run's recording, one video per harness: while episode n plays (begin(n) to end(n), the
               session's run_harness) its frames go into an H.264 MP4 (PyAV), media/recording-<n>.mp4, and
               media/frames-<n>.jsonl says which game time and wall time each video frame shows (one line per frame,
               in order). Frames outside every episode (the game running while the agent probes it) aren't kept.
               An episode's video ends on a picture taken as it ended, held on screen for HOLD_MS. Without PyAV the
               JPEGs are kept as they came, media/frames-<n>/<k>.jpg. For a plugin that can't play an MP4 (Godot),
               also media/flipbook-<n>/: small JPEGs at a fixed rate of the video's time. The latest frames, in an
               episode or not, are kept in memory too, for describe_frames (autopilot/vision.py). The run's report
               shows the video of the episode the agent's report names as the one that shows the result best (its
               `episode`), else the last episode's.
               In a game that plays several players in one editor (the plugin's hello says "players" and "instances"),
               each other player is recorded too, from an episode's begin, up to MAX_PLAYERS: player k's video is
               media/recording-<n>-p<k>.mp4, with media/frames-<n>-p<k>.jsonl, at player 1's rate (FPS; set_fps
               changes player 1's only, so a later set_fps leaves the others at FPS). The result's
               `recordings` lists every player's video of the episode shown, player 1's first; a player with none
               gets an alert in the report saying why (a plugin that records player 1 only, no picture of it).
    still()    one still: media/stills/<seq>-<reason>.jpg, with a line in media/stills.jsonl.

Both only when the plugin says it can capture (hello `features` has "media"). Nothing here may slow the game or the
run: the recording is encoded in a thread of its own, frames that pile up are dropped, and every failure is logged and
otherwise ignored.
"""

import base64
import itertools
import json
import os
import queue
import threading
import time
from fractions import Fraction

from .bridge import _player_of

FPS = 5  # frames a second the plugin is asked for, for every player it records
MAX_PLAYERS = 4  # players recorded in one run, at most (a game that plays more: the first MAX_PLAYERS)
# Seconds an episode's end waits for another player's picture, one player after another: player 1's 10 and 3 others'
# make 10 + 3 x 2 = 16, inside the 20 the sandbox gives the whole end (sandbox.py)
OTHER_END_TIMEOUT = 2
MAX_DIM = 960  # the recording's longer side, at most
QUALITY = 75  # the plugin's JPEG quality, 1-100
STILL_DIM = 1920
STILL_QUALITY = 90
QUEUE = 64  # frames waiting to be encoded, at most (more are dropped: the encoder fell behind)
FOLLOW_EVERY = 1.0  # seconds between looks at the plugin's connection while recording (a reconnect: asked again)
RETRY_START_EVERY = 5.0  # seconds between asks when the plugin refused to start recording (no picture yet)
CRF = 28  # x264's quality (lower: better, bigger)
HOLD_MS = 1000  # how long an episode's last picture stays on screen at the end of its video
MEDIA = "media"
# The recording as JPEG frames, for a plugin that can't play an MP4 (Godot's player takes only Ogg Theora): frames a
# second of the video's time, their longer side at most, JPEG quality (2-31: lower is better)
FLIPBOOK = "flipbook"
FLIPBOOK_FPS = 2
FLIPBOOK_DIM = 640
FLIPBOOK_QSCALE = 6


def can_capture(link):
    """Whether the plugin says it can capture the game's picture."""
    hello = getattr(link, "hello", None) or {}
    return "media" in (hello.get("features") or [])


def _even(n):
    return max(2, int(n) // 2 * 2)


def qscale(quality):
    """A JPEG quality (1-100, as plugins are asked for) as FFmpeg's mjpeg qscale (2-31: lower is better)."""
    q = max(1, min(100, int(quality)))
    return round(2 + (100 - q) * 29 / 99)


def jpeg_of(picture, quality=QUALITY):
    """The picture of a `frame` or of a `capture` answer, as JPEG bytes: its `jpeg` (base64) as it is, or its `png` (a
    plugin that can't encode a JPEG: LÖVE) made a JPEG of that quality. b"" for neither, or a PNG that can't be read."""
    data = picture.get("jpeg")
    if data:
        return base64.b64decode(data)
    data = picture.get("png")
    if not data:
        return b""
    import av

    try:
        frames = av.CodecContext.create("png", "r").decode(av.Packet(base64.b64decode(data)))
    except (ValueError, av.FFmpegError) as e:
        print(f"note: a PNG picture that can't be read: {e}")
        return b""
    if not frames:
        return b""
    frame = frames[-1]
    c = av.CodecContext.create("mjpeg", "w")
    c.width, c.height = _even(frame.width), _even(frame.height)  # (4:2:0 needs even sides: an odd one loses a pixel)
    c.pix_fmt = "yuvj420p"
    c.time_base = Fraction(1, 25)
    c.qscale = qscale(quality)
    picture_yuv = frame.reformat(width=c.width, height=c.height, format="yuvj420p")
    return b"".join(bytes(p) for p in list(c.encode(picture_yuv)) + list(c.encode(None)))


class Encoder:
    """Frames (JPEG bytes, wall time) into an H.264 MP4 whose frame times follow the wall clock (variable frame
    rate). The first frame's size is the video's: later frames of another size are scaled to it."""

    def __init__(self, path, fps=FPS, flipbook=None):
        import av

        self.av = av
        self.container = av.open(path, mode="w")
        self.stream = None
        self.fps = fps
        self.decoder = av.CodecContext.create("mjpeg", "r")
        self.wall0 = None
        self.last_pts = -1
        self.size = None
        self.frames = 0
        self.picture = None  # (the last picture encoded, for hold())
        self.flipbook = flipbook  # (a Flipbook: the video's pictures as JPEGs too)

    def _open(self, width, height):
        self.size = (_even(width), _even(height))
        # (the rate as a fraction: a float one, 8.0 from an episode filmed closely (vision.Describer.filming), fails
        # every frame in PyAV ("'float' object has no attribute 'numerator'"): the episode had no video)
        s = self.container.add_stream("libx264", rate=Fraction(self.fps).limit_denominator(1000))
        s.width, s.height = self.size
        s.pix_fmt = "yuv420p"
        s.time_base = Fraction(1, 1000)
        s.codec_context.time_base = Fraction(1, 1000)
        # (no B-frames: with them each frame is decoded before its time, and the MP4's media length, counted in decode
        # times, comes out frames short of its last picture: a player going by it never shows the video's end)
        s.options = {"preset": "veryfast", "crf": str(CRF), "g": str(max(1, round(self.fps * 2))), "bf": "0"}
        self.stream = s

    def add(self, jpeg, wall):
        """Encode one frame. Returns whether it went into the video (False: it couldn't be decoded, or its time isn't
        after the last frame's)."""
        pictures = self.decoder.decode(self.av.Packet(jpeg))  # (a JPEG is a whole picture: one packet)
        if not pictures:
            return False
        picture = pictures[-1]
        if self.stream is None:
            self._open(picture.width, picture.height)
            self.wall0 = wall
        pts = int(round((wall - self.wall0) * 1000))
        if pts <= self.last_pts:
            return False
        self._put(picture, pts)
        self.frames += 1
        return True

    def _put(self, picture, pts):
        frame = picture.reformat(width=self.size[0], height=self.size[1], format="yuv420p")
        frame.pts, frame.time_base = pts, Fraction(1, 1000)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)
        self.last_pts = pts
        self.picture = picture
        if self.flipbook is not None:
            try:
                self.flipbook.add(picture, pts)
            except Exception as e:  # noqa: BLE001 - the video goes on without it
                print(f"note: no more flipbook frames ({type(e).__name__}: {e})")
                self.flipbook = None

    def hold(self, ms):
        """The last picture on screen ms longer: the same picture again ms after it. (An MP4's last frame lasts no time
        at all: without this, the video's last moment, the episode's end, would flash by unseen.)"""
        if self.picture is not None and ms > 0:
            self._put(self.picture, self.last_pts + int(ms))

    def close(self):
        try:
            if self.flipbook is not None:
                self.flipbook.close()
        except Exception as e:  # noqa: BLE001
            print(f"note: the flipbook's last frames are missing ({type(e).__name__}: {e})")
        try:
            if self.stream is not None:
                for packet in self.stream.encode(None):
                    self.container.mux(packet)
        finally:
            self.container.close()


class Flipbook:
    """The recording's pictures as small JPEGs, folder/000000.jpg, 000001.jpg...: frame i shows the video's time
    i / fps seconds: the newest picture by then (a time with no new picture, the game paused, shows the last one).
    The last picture gets a frame of its own."""

    def __init__(self, folder, fps=FLIPBOOK_FPS, max_dim=FLIPBOOK_DIM):
        import av

        self.av = av
        self.folder, self.fps, self.max_dim = folder, fps, max_dim
        os.makedirs(folder, exist_ok=True)
        self.encoder = None
        self.size = None
        self.next = 0  # the next frame's number
        self.newest = None  # the newest picture (scaled), and its time in ms: shown by the frames up to the next one's
        self.newest_pts = 0
        self.jpeg = None  # (the newest picture as a JPEG, once encoded)

    def _open(self, width, height):
        scale = min(1.0, self.max_dim / max(width, height))
        self.size = (_even(width * scale), _even(height * scale))
        c = self.av.CodecContext.create("mjpeg", "w")
        c.width, c.height = self.size
        c.pix_fmt = "yuvj420p"
        c.time_base = Fraction(1, self.fps)
        c.qscale = FLIPBOOK_QSCALE
        self.encoder = c

    def _write_newest(self, upto):
        """The newest picture as frames next..upto-1."""
        if self.newest is None or upto <= self.next:
            return
        if self.jpeg is None:
            self.newest.pts = self.next
            self.jpeg = b"".join(bytes(p) for p in self.encoder.encode(self.newest))
        while self.next < upto:
            with open(os.path.join(self.folder, f"{self.next:06d}.jpg"), "wb") as f:
                f.write(self.jpeg)
            self.next += 1

    def add(self, picture, pts_ms):
        """A picture of the video at pts_ms (after the last one's): the frames before its time get the one before."""
        if self.encoder is None:
            self._open(picture.width, picture.height)
        self._write_newest(-(-pts_ms * self.fps // 1000))  # (the frames whose time is before pts_ms)
        self.newest = picture.reformat(width=self.size[0], height=self.size[1], format="yuvj420p")
        self.newest_pts, self.jpeg = pts_ms, None

    def close(self):
        """The newest picture's frames: up to its time, and one at least."""
        self._write_newest(max(self.newest_pts * self.fps // 1000, self.next) + 1)


class Clip:
    """One episode's video (Recorder): media/recording-<n>.mp4 and media/frames-<n>.jsonl, made at its first frame;
    the JPEGs as they came, media/frames-<n>/, when there is no encoder."""

    def __init__(self, folder, n, fps, flipbook, suffix=""):
        self.folder, self.n, self.fps, self.flipbook = folder, n, fps, flipbook
        self.suffix = suffix  # (after the episode's number in its files' names: "-p<k>" for player k > 1, Recorder)
        self.index = None  # (frames-<n>.jsonl, opened at the first frame: an episode with none leaves no file)
        self.encoder = None
        self.tried = False  # (whether the encoder was tried: once, at the first frame)
        self.problem = None  # (why it is JPEGs, not a video)
        self.kept = 0
        self.wall0 = self.wall_end = None  # (its first and last frame's wall time: the video's time 0 is wall0)

    @property
    def video(self):
        return os.path.join(self.folder, f"recording-{self.n}{self.suffix}.mp4")

    def keep(self, jpeg, line):
        """A frame of the episode (line: its game and wall time, as frames-<n>.jsonl says it)."""
        wall = line["wall"]
        if not self.tried:
            self.tried = True
            try:
                flipbook = None
                if self.flipbook:
                    try:
                        flipbook = Flipbook(os.path.join(self.folder, f"{FLIPBOOK}-{self.n}{self.suffix}"))
                    except Exception as e:  # noqa: BLE001 - the video without it
                        print(f"note: no flipbook ({type(e).__name__}: {e})")
                self.encoder = Encoder(self.video, self.fps, flipbook)
            except Exception as e:  # noqa: BLE001 - no PyAV, or no H.264 encoder: the JPEGs are kept as they are
                print(f"note: recording as JPEG frames ({type(e).__name__}: {e})")
                self.problem = (f"the video couldn't be made ({type(e).__name__}: {e}): its pictures are in "
                                f"{os.path.join(self.folder, f'frames-{self.n}{self.suffix}')}")
        line = {"frame": self.kept, **line}
        if self.encoder is not None:
            if not self.encoder.add(jpeg, wall):
                return False
            line["pts_ms"] = self.encoder.last_pts
            self.wall0 = self.encoder.wall0
        else:
            frames = os.path.join(self.folder, f"frames-{self.n}{self.suffix}")
            os.makedirs(frames, exist_ok=True)
            name = f"{self.kept:06d}.jpg"
            with open(os.path.join(frames, name), "wb") as f:
                f.write(jpeg)
            line["file"] = name  # (in the episode's frames folder: media/frames-<n>/, episodes/<n>/frames/ as sent)
            self.wall0 = self.wall0 if self.wall0 is not None else wall
        self.wall_end = wall
        if self.index is None:
            self.index = open(os.path.join(self.folder, f"frames-{self.n}{self.suffix}.jsonl"), "a", encoding="utf-8")
        self.index.write(json.dumps(line) + "\n")
        self.index.flush()
        self.kept += 1
        return True

    def close(self):
        try:
            if self.encoder is not None:
                if self.encoder.frames:
                    self.encoder.hold(HOLD_MS)
                self.encoder.close()
        finally:
            if self.index is not None:
                self.index.close()

    def seconds(self):
        return round(max(self.encoder.last_pts, 0) / 1000, 3) if self.encoder is not None else None

    def summary(self):
        """What run.json says of it: its frames, its first and last frame's wall time (the video's time 0 is wall0) and
        its length (None: JPEGs, not a video)."""
        made = self.encoder is not None and self.encoder.frames
        return {"episode": self.n, "frames": self.kept, "wall0": self.wall0, "wall_end": self.wall_end,
                "seconds": self.seconds() if made else None}


class Recorder:
    """The run's recording, from `record start` to stop(), kept episode by episode (begin(n) to end(n)). Use as
    `with Recorder(link, folder):`. flipbook: keep its pictures as JPEGs too (media/flipbook-<n>/, Flipbook), for a
    plugin that can't play the MP4.

    In a game that plays several players in one editor (Unreal's multiplayer Play In Editor), player 1's Recorder (this
    one, player=1) starts one more for each other player at an episode's begin (Recorder(player=k), up to MAX_PLAYERS)
    and passes begin, end and stop on to them. Player k's asks `record` and `capture` for "player" k, keeps only the
    frames that say "player" k, and writes media/recording-<n>-p<k>.mp4 (frames-<n>-p<k>.jsonl...)."""

    def __init__(self, link, folder, fps=FPS, max_dim=MAX_DIM, quality=QUALITY, flipbook=False, player=1):
        from .vision import Frames

        self.link = link
        self.player = player
        self.base = folder  # (the run's folder: the other players' Recorders keep theirs in it too)
        self.folder = os.path.join(folder, MEDIA)
        self.fps, self.max_dim, self.quality = fps, max_dim, quality
        self.flipbook = flipbook
        self.frames = Frames()  # (the latest frames, for describe_frames: autopilot/vision.py)
        self.queue = queue.Queue(maxsize=QUEUE)
        self.thread = None
        self.clip = None  # the episode being recorded (the encoder's thread's: begin and end reach it in order)
        self.clips = []  # the episodes recorded, in order
        self.received = self.dropped = self.kept = 0
        self.outside = 0  # frames that came while no episode played (not kept but for describe_frames)
        self.started = False
        self._listening = None
        self.problem = None  # why the game isn't recorded (the start refused, no encoder...), for missing()
        self._stopping = threading.Event()
        self._follower = None
        # Whether the plugin pictures this player: player 1 always; player k once a frame that says "player" k has
        # come. Until then player k's end `capture` isn't sent: it could answer with player 1's picture. (Its `record
        # stop` is: player k is only recorded on a plugin that records each player apart, _players)
        self.confirmed = player == 1
        self.others = {}  # (player 1's: the other players' Recorders, by player)
        # (player 1's: the other players of a game whose plugin records player 1 only, counted once a run; None: not
        # counted)
        self.one_only = None
        self._apart = frozenset()  # (player 1's: the players whose frames aren't its own; replaced whole, read by the
        # bridge's thread)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False

    def start(self):
        if not can_capture(self.link):
            self.problem = "the game can't be recorded here: the plugin can't capture its picture (no rendering)"
            return False
        os.makedirs(self.folder, exist_ok=True)
        self._listen()
        self.thread = threading.Thread(target=self._encode, name="recorder", daemon=True)
        self.thread.start()
        self._ask_start()
        self._follower = threading.Thread(target=self._follow, name="recorder-follow", daemon=True)
        self._follower.start()
        return self.started

    def _connection(self):
        """The plugin's connection now (a LiveLink's newest) and how often it has resumed."""
        current = getattr(self.link, "current", self.link)
        return current, getattr(current, "resumes", 0)

    def _listen(self):
        """Take the frames of the plugin's connection now (and no other's)."""
        listeners = getattr(self._connection()[0], "frame_listeners", None)
        if listeners is self._listening:
            return
        if self._listening is not None and self.on_frame in self._listening:
            self._listening.remove(self.on_frame)
        self._listening = None
        if isinstance(listeners, list):
            listeners.append(self.on_frame)
            self._listening = listeners

    def _args(self, args):
        """A request's args, for this Recorder's player ("player" k; player 1's say none, as before)."""
        return {**args, "player": self.player} if self.player > 1 else args

    def _ask_start(self, quiet=False):
        """`record start`; True once the plugin records."""
        try:
            answer = self.link.request("record", self._args({"action": "start", "fps": self.fps,
                                                             "max_dim": self.max_dim, "quality": self.quality}))
        except Exception as e:  # (no picture: a headless game, a hidden window; an old plugin)
            if not quiet:
                print(f"note: the game isn't recorded: {e}")
            if not self.started:
                self.problem = f"recording couldn't start: {e}"
            return False
        self.started = True
        self.problem = None
        print(f"Recording the game: {answer}" if self.player == 1 else f"Recording player {self.player}: {answer}")
        return True

    def _follow(self):
        """Record on through the run: a plugin ends its recording with its connection (a reconnect, Unity's script
        reload), so it is asked again on the new one; and a start the plugin refused (no picture yet: the game not
        running, its window hidden) is asked again now and then."""
        seen = self._connection()
        tried = time.monotonic()
        while not self._stopping.wait(FOLLOW_EVERY):
            now = self._connection()
            if now[0] is not seen[0] or now[1] != seen[1]:
                seen = now
                self._listen()
                if self._ask_start(quiet=True):
                    print("Recording again: the plugin reconnected")
            elif not self.started and time.monotonic() - tried >= RETRY_START_EVERY:
                tried = time.monotonic()
                self._ask_start(quiet=True)

    def set_fps(self, fps):
        """Record at fps frames a second from now (a `record start` while recording restarts it with the new settings);
        the reconnects after this ask for it too."""
        self.fps = fps
        if self.started:
            self._ask_start(quiet=True)

    def on_frame(self, frame):
        """A `frame` from the plugin (the bridge's thread: never blocks). Another player's frames aren't this
        Recorder's: player k keeps only the frames that say "player" k; player 1 leaves out those of a player with a
        Recorder of its own (and keeps the rest: a game side by side's frames say its player, bridge.Lane)."""
        player = _player_of(frame)
        if self.player > 1:
            if player != self.player:
                return
            self.confirmed = True
        elif player in self._apart:
            return
        self.received += 1
        try:
            self.queue.put_nowait(frame)
        except queue.Full:
            self.dropped += 1

    def begin(self, n):
        """Episode n starts playing: its frames from now on go into its own video (the session's run_harness). Player
        1's first starts a Recorder for each other player the game plays now (asked here: when the run starts, the game
        isn't playing yet)."""
        if self.thread is None:
            return
        if self.player == 1:
            self._start_others()
        self._mark(("begin", n))
        for other in list(self.others.values()):
            other.begin(n)

    def _players(self):
        """How many players the game plays now that can be recorded, up to MAX_PLAYERS; 1 when the plugin doesn't
        record each player apart. A plugin that says "players" (several in one game) but not "instances" (built before
        per-player recording: Unreal's, Roblox Studio) answers a `record start` for another player by starting player
        1's again, so it is never asked: its game's players are counted once a run all the same, for players_missing."""
        features = (getattr(self.link, "hello", None) or {}).get("features") or []
        if "players" not in features:
            return 1
        if "instances" not in features:
            if self.one_only is None:
                self.one_only = list(range(2, self._count() + 1))
            return 1
        return self._count()

    def _count(self):
        """How many players the game plays now, up to MAX_PLAYERS (its context's `net.players` and `players`); 1 when
        they can't be counted."""
        try:
            context = self.link.request("context", timeout=5) or {}
            net = context.get("net") or {}
            count = max(int(net.get("players") or 1), len(context.get("players") or []))
        except Exception as e:  # noqa: BLE001 - player 1 is recorded as before
            print(f"note: only player 1 is recorded: the game's players couldn't be counted ({type(e).__name__}: {e})")
            return 1
        return max(1, min(count, MAX_PLAYERS))

    def _start_others(self):
        """A Recorder for each other player the game plays now that has none yet (player 1's)."""
        for k in range(2, self._players() + 1):
            if k in self.others:
                continue
            other = Recorder(self.link, self.base, FPS, self.max_dim, self.quality, self.flipbook, player=k)
            self._apart = frozenset([*self.others, k])  # (before it listens: player k's frames are never player 1's)
            other.start()
            self.others[k] = other

    def end(self, n):
        """Episode n has ended: its video ends on a picture of the game taken now, as the episode left it (the last
        frame sent may be up to a frame's time before the end), held on screen for HOLD_MS."""
        if self.thread is None:
            return
        last = None
        if self.started and self.confirmed:
            try:
                asked = time.time()  # (stamped as frames are: when the picture was asked for)
                shot = self.link.request("capture", self._args({"max_dim": self.max_dim, "quality": self.quality}),
                                         timeout=10 if self.player == 1 else OTHER_END_TIMEOUT)
                if shot.get("jpeg") or shot.get("png"):
                    last = {**shot, "n": "end", "wall": asked}
            except Exception as e:  # noqa: BLE001 - the video ends on its last frame
                whose = "" if self.player == 1 else f" (player {self.player})"
                print(f"note: no picture of episode {n}'s end{whose}: {type(e).__name__}: {e}")
        self._mark(("end", n, last))
        for other in list(self.others.values()):
            other.end(n)

    def _mark(self, mark):
        try:
            self.queue.put(mark, timeout=10)  # (never dropped: the encoder's thread takes them in order)
        except queue.Full:
            print(f"note: the recording missed episode {mark[1]}'s {mark[0]} (the encoder fell behind)")

    def _encode(self):
        while True:
            item = self.queue.get()
            if item is None:
                break
            try:
                if isinstance(item, tuple):
                    self._episode(*item)
                else:
                    self._keep(item)
            except Exception as e:  # noqa: BLE001 - one bad frame never ends the recording
                print(f"note: a frame couldn't be recorded: {type(e).__name__}: {e}")
        self._close_clip()

    def _episode(self, what, n, last=None):
        if what == "begin":
            self._close_clip()  # (one whose end never came)
            self.clip = Clip(self.folder, n, self.fps, self.flipbook, "" if self.player == 1 else f"-p{self.player}")
        elif self.clip is not None and self.clip.n == n:
            if last is not None:
                self._keep(last, final=True)
            self._close_clip()

    def _close_clip(self):
        clip, self.clip = self.clip, None
        if clip is None:
            return
        try:
            clip.close()
        except Exception as e:  # noqa: BLE001
            print(f"note: episode {clip.n}'s video didn't close cleanly: {type(e).__name__}: {e}")
        self.clips.append(clip)
        if clip.problem:
            self.problem = clip.problem

    def _keep(self, frame, final=False):
        jpeg = jpeg_of(frame, self.quality)  # (the encoder's thread: a PNG is made a JPEG off the bridge's)
        if not jpeg:
            return
        wall = float(frame.get("wall") or time.time())
        t = frame.get("t")
        if not final:
            self.frames.add(jpeg, float(t) if isinstance(t, (int, float)) else None, wall, frame.get("width"),
                            frame.get("height"))
        if self.clip is None:
            self.outside += 1
            return
        line = {"n": frame.get("n"), "t": t, "wall": round(wall, 3), "width": frame.get("width"),
                "height": frame.get("height")}
        if final:
            line["final"] = True  # (the picture taken as the episode ended)
        if self.clip.keep(jpeg, line):
            self.kept += 1

    def stop(self):
        for other in list(self.others.values()):  # (first: player 1's count line stays the log's last)
            other.stop()
        self._stopping.set()
        if self._follower is not None:
            self._follower.join(timeout=30)
        if self.started:  # (player k's too before its first frame: else the plugin records it on till it disconnects)
            try:
                self.link.request("record", self._args({"action": "stop"}), timeout=10)
            except Exception:
                pass
        if self._listening is not None and self.on_frame in self._listening:
            self._listening.remove(self.on_frame)
        if self.thread is not None:
            self.queue.put(None)
            self.thread.join(timeout=60)
            whose = "" if self.player == 1 else f" (player {self.player}, {self.fps} fps)"
            print(f"Recording{whose}: {self.kept} frames kept in {len(self.clips)} episode videos, of {self.received} "
                  f"received ({self.outside} outside the episodes, {self.dropped} dropped)")

    def last_clip(self):
        """The last episode with a video (None: none has one)."""
        return next((c for c in reversed(self.clips) if c.encoder is not None and c.encoder.frames), None)

    def clip_of(self, episode):
        """Episode n's video, when it has one (None: no such episode, or it got no frames)."""
        return next((c for c in self.clips if c.n == episode and c.encoder is not None and c.encoder.frames), None)

    def summary(self):
        """What run.json says of the recording: its counts and each episode's video; player 1's also "players", each
        other player's recording by player (when the game played several), and those say their "player" and "fps"."""
        summary = {"frames": self.kept, "received": self.received, "dropped": self.dropped, "outside": self.outside,
                   "episodes": [c.summary() for c in self.clips if c.kept]}
        if self.player > 1:
            summary.update(player=self.player, fps=self.fps)
        if self.others:
            summary["players"] = {str(k): other.summary() for k, other in sorted(self.others.items())}
        return summary

    def shown(self, episode=None):
        """The recording as the plugin's report shows it (the result's `recording`, docs/protocol.md), once stopped:
        the video of the episode the report named (`episode`: the one that shows the result best), else the last
        episode's; {"video": its path, "seconds", "episode": its number, and with a flipbook "frames": its folder,
        "frames_fps"; "instead_of": the episode named, when that one has no video and the last one's is shown}; None
        when there is no video."""
        clip = self.clip_of(episode) if episode is not None else None
        instead = episode is not None and clip is None
        clip = clip or self.last_clip()
        if clip is None:
            return None
        encoder = clip.encoder
        shown = {"video": os.path.abspath(clip.video), "seconds": clip.seconds(), "episode": clip.n}
        if instead:
            shown["instead_of"] = episode
        if encoder.flipbook is not None and encoder.flipbook.next:
            shown.update(frames=os.path.abspath(encoder.flipbook.folder), frames_fps=encoder.flipbook.fps)
        return shown

    def missing(self):
        """Why the run has no video (the result's `no_recording`), once stopped; None when it has one."""
        if self.shown() is not None:
            return None
        if self.problem:
            return self.problem
        if not self.received:
            return "no picture came from the game while it played"
        if not self.clips:
            return "no harness played the game, so there was nothing to record"
        return f"none of the game's {self.received} pictures could be recorded"

    def players_shown(self, episode):
        """The other players' videos of an episode (player 1's Recorder), once stopped: [{"player": k, "video": its
        path, "seconds", "episode", and with a flipbook "frames", "frames_fps"}] in player order; a player with no video
        of it is left out (players_missing says why)."""
        shown = []
        for k, other in sorted(self.others.items()):
            clip = other.clip_of(episode)
            if clip is None:
                continue
            item = {"player": k, "video": os.path.abspath(clip.video), "seconds": clip.seconds(), "episode": clip.n}
            if clip.encoder.flipbook is not None and clip.encoder.flipbook.next:
                item.update(frames=os.path.abspath(clip.encoder.flipbook.folder), frames_fps=clip.encoder.flipbook.fps)
            shown.append(item)
        return shown

    def players_missing(self, episode=None):
        """Why other players have no video (player 1's Recorder), once stopped: {k: why}, of an episode when given,
        else of the whole run; {} when every other player has one (or the game played one player)."""
        missing = {k: ("this plugin records player 1 only (an Autopilot plugin built before per-player recording, or "
                       "Roblox Studio)") for k in self.one_only or []}
        for k, other in sorted(self.others.items()):
            if (other.clip_of(episode) if episode is not None else other.last_clip()) is not None:
                continue
            if other.problem:
                missing[k] = other.problem
            elif not other.confirmed:
                missing[k] = (f"the plugin sent no picture of player {k} (a plugin that records player 1 only: an "
                              "older Unreal plugin, Roblox Studio)")
            elif episode is not None:
                missing[k] = f"no frames of player {k} in episode {episode}"
            else:
                missing[k] = f"none of player {k}'s {other.received} pictures could be recorded"
        return missing


_seq = itertools.count(1)
_seq_lock = threading.Lock()


def still(link, folder, reason, extra=None, t=None):
    """One still of the game's view now, saved in folder/media/stills/. Returns its path relative to folder, or None
    (no picture, or the plugin can't capture). Never raises."""
    if not can_capture(link):
        return None
    try:
        asked = time.time()  # (the plugin captures the frame drawn next: the still's time, as frames are stamped)
        shot = link.request("capture", {"max_dim": STILL_DIM, "quality": STILL_QUALITY}, timeout=15)
        jpeg = jpeg_of(shot, STILL_QUALITY)
        if not jpeg:
            return None
        with _seq_lock:
            n = next(_seq)
        stills = os.path.join(folder, MEDIA, "stills")
        os.makedirs(stills, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(reason))[:40]
        name = f"{time.strftime('%H%M%S')}-{n:04d}-{safe}.jpg"
        with open(os.path.join(stills, name), "wb") as f:
            f.write(jpeg)
        line = {"file": f"stills/{name}", "reason": reason, "t": shot.get("t", t), "wall": round(asked, 3),
                "width": shot.get("width"), "height": shot.get("height"), **(extra or {})}
        with _seq_lock, open(os.path.join(folder, MEDIA, "stills.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, default=str) + "\n")
        return f"{MEDIA}/stills/{name}"
    except Exception as e:  # noqa: BLE001
        print(f"note: no still ({reason}): {type(e).__name__}: {e}")
        return None


def still_later(link, folder, reason, extra=None, t=None):
    """still() in a thread of its own: the caller (an episode playing) never waits for it."""
    threading.Thread(target=still, args=(link, folder, reason, extra, t), name="still", daemon=True).start()

