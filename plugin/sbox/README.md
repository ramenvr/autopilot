# Autopilot for s&box

C# that runs in the s&box editor, connects to Autopilot on this machine and lets it play the game in the editor, with a
panel to start runs from. Modelled on the Unity plugin: the same requests, answers, detector names and limits.

## Try it

1. In this checkout: `pip install -e .`, then `python plugin/sbox/install.py <project folder>`. It copies the plugin into
   the project's `Editor/Autopilot/` and notes which `autopilot` command to start. Run it again after an update;
   `--remove` takes it out. (An editor opened on a project whose editor code doesn't compile can stay at its start:
   install into an open editor when in doubt.)
2. Open the Autopilot panel from the editor's View menu. It starts the agent service itself, and ends it with the editor.
3. The first time, choose in Setup how runs are paid for: an Aura plan, or your own keys.
4. Say what to test, press Run. Or Explore, to have it look for bugs.

`python plugin/sbox/package.py` builds a download, for people without this checkout: a zip to unpack into a project's folder.
It carries the agent service, which the panel's Install button installs for the user, as the other engines' downloads do.

Reports are written to the project's `.sbox/autopilot/`, and listed in the panel's History. To run the service yourself,
on a port of its own, write the number in `.sbox/autopilot_port`: the panel then starts none.

`autopilot regress --project <project folder>` replays the project's confirmed tests: it starts the editor with its window
minimized, plays, and closes it. With the project open already it uses that editor.
With `--on-save` it stays, and replays them each time the game's code is saved, once s&box has swapped the change in: the
editor stays open, the level starts over. With `--recorded` too, no replay costs anything.

## What's where

| File | What it does |
| --- | --- |
| `AutopilotLink.cs` | The connection: hello, requests and answers, events, heartbeat |
| `Ops.cs` | The requests: session, levels, find, transforms, trace, view, sonar, pointer |
| `Ui.cs` | The texts and controls on screen, clickable panels among them, and using them |
| `Looks.cs` | How things look; what the player holds, touches and has overhead |
| `Space.cs` | The view's openings (doorways) and ways up (ramps, stairs) |
| `World.cs` | Object paths, the kit frame, reads, writes and calls |
| `Body.cs` | The player: the one chosen (`context {"player"}`), `PlayerController`, `CharacterController`, tagged `player`, or named Player |
| `Hands.cs` | Keys, mouse buttons, pointer, look and gamepad; keeping the person's own input out |
| `Watch.cs`, `Detectors.cs`, `Media.cs` | `watch`; the bug detectors and the game's log; stills and recordings |
| `Step.cs` | `timestep`: every frame of the game the same length |
| `Recording.cs` | The player for a finished run's recording |
| `Decisions.cs`, `Steps.cs` | A run's decisions (`jev` frames), kept with it in `decisions.jsonl`; and the page that lists them |
| `Scores.cs` | `scores`: what the game sends to s&box's leaderboards and achievements, held back and read |
| `Players.cs` | `players`: a second copy of the game that joins and leaves |
| `Run.cs`, `Panel.cs` | The run going, past runs, models and setup; and the panel that shows them |
| `Service.cs` | Finding and starting the agent service; an editor Autopilot itself started (`-Playtest...`) |

## How input gets in

- **Keys, mouse buttons and the pointer** go to the engine's internal `Sandbox.Engine.InputRouter`, through reflection,
  as the window's own do. They work while the editor isn't in front. It isn't public API: an engine update can move it,
  and the plugin then says so (`Hands.Bind`).
- **Mouse look** is added to `Input.AnalogLook` just before the game's update. The engine zeroes its own look while the
  mouse isn't captured, which it can't be without focus.
- **The gamepad** is one of our own, plugged into the same router at its first use and out when play ends. It goes first,
  before any real one, as the engine plays with the first there is.
- **Clickable panels** are found by the listeners a panel has (`Panel._eventListeners`, not public either: without it only
  s&box's own controls are listed).
- **The person's own input** is kept out while a run plays: the game's view is told it has no focus, and SDL's key, mouse
  and gamepad events are off until the run ends (`Hands.KeepOut`). The editor and the panel's Stop work as ever.

## What the panel shows

- **Test**: what to test, the run going (a hint, or Redirect), its result, recording and tokens by model; and what the engine's
  checks found, each with Not a bug, which mutes it in this project.
- **Steps**: each decision, as it is made: what the agent could do, how sure it was of each, and what it saw. All or only
  the changes, or by an action's name.
- **History**: past runs, shown again with their steps, recording and tokens.
- **Setup**: how runs are paid for; how to play this game (Autopilot's instructions for the project, `workflows/all.md`)
  and how it is meant to work (sent with each run, kept in the project's cookies on this computer);
  what Autopilot remembers of the game, and resetting it.

## What only s&box has

- **Scores** (`Scores.cs`): while Autopilot plays, and until that play ends, the engine's senders of stats and achievements
  (`Sandbox.Backend`, not public API) are ours: this game's are kept and told to the brain, everything else goes on. When an
  engine update moved them, the plugin says so in the log and the answer, and scores are sent as in any play. A game that
  isn't on the Workshop sends none. Other services (cloud storage, web requests) aren't held.
- **A second player** (`Players.cs`): the editor's own "Join via new instance", in a private lobby. It opens a window, runs
  no editor code (nobody plays it, and its own scores aren't held), and is closed with the play it joined.
- **Replays on each save**: `regress --on-save`, above.
- **Fix and test again**: the steps for the user's own coding agent are in `autopilot/assistants/SKILL.md`.

## Time and recordings

- **The fixed timestep** sets the length the engine gives a frame (`RealTime.Delta`) as the frame begins, from the engine's
  own list of what waits for the next frame (`FrameStartWaiters`). Neither is public API. The editor then draws no faster
  than the step asks. It ends with the play it was asked in.
- **A recording** is copied to the run's folder (`recording.mp4`) and played in the panel by the editor's own video widget,
  which only opens files under `.sbox`: one kept elsewhere (`-PlaytestReportDir`) opens in the computer's player.

## Not there, that other engines have

- The view's finer details that Autopilot itself never reads: a slope's own top surface (ramps are in `ways_up`), a character's
  body centre, own boxes of turned things.
- Playing several players (Unreal's plugin alone does; not Unity's either): the second player runs no editor code. Nor the
  game going on with a new host once the editor's leaves: Autopilot can't play there.
- Runs on a published game (`regress --build`, `qa`), for the same reason. Both need a part of the plugin in the game's own
  code, where s&box is stricter: a web socket to this computer only on ports 80, 443, 8080 and 8443 (any in a standalone
  build; `Http.IsAllowedAsync`), and no reflection, so input by `Input.SetAction`. Not tried yet.
- Windowless runs: s&box's editor has no such mode, so it needs a desktop and a graphics card, which many build machines lack.
- Hiding a key as it is typed: s&box's text box has no way to.
- An official release (`package.py` builds a download). s&box isn't named in Autopilot's help texts.

## Tests

`tests/test_sbox.py` needs no editor. The live ones need s&box open on a test project (`tests/kit_live.py` says how it is
made), one at a time: `tests/kit_live.py` (playing), `tests/space_live.py` (ramps, stairs, doorways),
`tests/features_live.py` (menus, dragging, gamepad, moving, a chosen player, looks, the timestep), `tests/services_live.py` (scores, and a second player: it opens a
window), `tests/plugin_live.py` (everything else), `tests/panel_live.py` (the panel's side of a run and the person's input, with a
stand-in brain). The panel's mouse wheel checks need the editor's window in front, and say SKIP when it isn't.
