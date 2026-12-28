
## The engine: s&box

- **Things are GameObjects**, named by their paths in the scene: `/Level/Door`; of several with one name under one
  parent, the second is `/Level/Door@1`. A component is `<object path>|<Type>` (`/Level/Door|Door`).
- **Finding things**: `game.actors("Door")`: the GameObjects with a component of that type (subclasses and interfaces
  too, `IPressable` among them); `game.actors("tag:enemy")`: those with a tag; `game.named("door")`: by name.
- **Reads and calls** (`game.get`, `game.props`, `game.call`, `game.describe`): on a component, its properties and
  fields, private ones too; on a GameObject, its own (`WorldPosition`, `Tags`, `Active`), else those of the component
  that has it, the game's own first. Values are s&box's: inches, x forward, y left, z up; Angles `{"pitch","yaw","roll"}`
  in degrees, yaw turning left and pitch down. `game.to_kit(value)` turns a position or velocity into the kit's frame.
- **The player** is the scene's `PlayerController`; without one, an object with a `CharacterController`, one tagged
  `player`, or one named Player. Its walk speed and jump are then read from the game's own component when it names them
  so (`WalkSpeed`, `MoveSpeed`, `JumpForce`...), else unknown. When it is something else (a sled, a car, a ship), or
  `game.pose()` says there is none, name it in setup(): `game.request("context", {"player": path})`; it is kept over
  restarts, and `""` goes back to finding it. The speed of one that a script moves is measured from its place; without
  colliders there is no ground, sonar or `walk_to` for it: steer by the game's own keys.
- **Input**: key names as everywhere (W, SpaceBar, E, LeftMouseButton, MouseX...). An input action goes by its name with
  a slash first: `game.press("/Jump")`, `game.hold("/Attack1")`; `game.context()["controls"]` lists them with keys. A
  press reaches what `PlayerController` looks at (`IPressable`) with its Use action, E by default.
- **Gamepad**: `Gamepad_LeftX`, `Gamepad_LeftY` (up is 1), `Gamepad_RightX`..., `Gamepad_FaceButton_Bottom` (A),
  `Gamepad_LeftTrigger`...: `game.hold("Gamepad_LeftY", 1)`, then `game.release(...)`. The game then plays with a
  controller (`Input.UsingController`) until a key or the mouse is used; `context()["controls"]` has each action's button.
- **UI**: `game.screen()` reads the texts of the PanelComponents on screen, by `<Component>.<element id>`. `game.ui()`
  lists what can be used: buttons, any panel that listens for clicks (`onclick=` in Razor), toggles, sliders, dropdowns
  and text fields, by `<Component>.<element id, else its words, else its class>` (`#2`, `#3` for more), with `label`,
  `enabled`, how it is set now, its place (`screen_x`, `screen_y`) and, for a bare arrow or +, the words `near` it.
  `game.ui_act(id=...)` clicks one; `action="set"` takes `value` (a toggle, a slider), `option` (a dropdown) or `text`;
  `action="drag", to=<another's id>` drags one onto another with the mouse (kinds `draggable`, `drop_target`).
- **Moving a way**: `game.request("move", {"direction": {"X", "Y", "Z"}, "seconds": 0.5})` walks that way of the world by
  the game's movement keys (`via`: `keys`, `stick`), and answers how far it went (`moved`).
- **Networking**: `game.context()["net"]["mode"]`: `standalone`, `listen_server`, `dedicated_server` or `client` (which
  can't be paused).
- **Watching**: `watch` tells what moved, turned, changed size, was shown or hidden, and which effects, lights and
  animations started or stopped. The mouse goes to a place with `game.pointer(x, y)`, `game.pointer(object=...)`.
- **The view** tells each visible thing's `look` (model `parts`, `lights`, `effects` playing, `highlighted`, `limp`,
  `texts` on it) and `label` (its first words), what is `held` (what hangs from the player or its camera), and for the
  body what it is `touching` and what is `overhead`. A script's manager with a whole level under it isn't a thing: what
  is under it are. When asked, `openings=True` (the doorways it sees, and `free`), `ways_up=True` (ramps and stairs up,
  with their lanes: `walk_to` climbs to a raised goal by them), with `openings_reach`; and `sonar=True`.
- **Levels** are the project's `.scene` files (`scenes/main.scene`).
- **Time**: `game.request("timestep", {"fixed": True, "fps": 30})` makes each frame's game time 1/fps, and plays no more
  than fps frames a second; `fixed: False` ends it, as a new session does.
- **Scores and achievements** (`Sandbox.Services`) aren't sent while you play: they are held back, and
  `game.request("scores")` reads them: `scores` (`name`, `how`: `set` or `added`, `value`, `calls`) and `achievements`
  since play began, with `why` when there is nothing to read. Compare a score with what the screen said.
- **A second player**: `game.request("players", {"action": "join"}, timeout=180)` opens a second copy of the game that
  joins this one (about a minute; do it in setup()), and answers its `id`, `name` and the `objects` it brought. Nobody
  plays it: it stands there. `{"action": "leave"}` (timeout=60) ends it as a crash would, and answers what it
  `left_behind`; `{}` lists the players. It leaves with a restart. Only for a request about joining or other players.
