
## The engine: the web (three.js)

- **The game is a web page** that draws with three.js (an Aura Slice, or any three.js page), played in a headless
  Chromium. Its HTML over the canvas (score, buttons, sliders, menus) is its interface: `game.screen()` reads its
  visible text (keyed by a CSS selector), `game.ui()` lists its buttons, links, inputs and sliders with CSS selectors as
  ids; `game.ui_act(id, "click")` clicks one, `game.ui_act(id, "set", value=...)` sets an input, a slider or a select.
- **Things are three.js objects**, named by their place in the scene graph: `/2:Submarine/0:Mesh` (child index, then
  the object's name, or its type when it has none). Only the indices count when a path is resolved. Many objects have no
  name: `game.all_actors()` is the scene's direct children and every named object; `game.actors("Mesh")` (a three.js
  type: Mesh, Group, Points, PerspectiveCamera...) finds by type, `game.named("enemy")` by name.
- **What a Slice exposes** (`AuraSlice.expose(name, fn)` in its code; `game.context()["exposed"]` lists the names) is
  the best read of its state: `game.get("slice", "speed")`, `game.get("slice")` for all of it. A Slice's
  `tests/*.js` read the same names (`t.read("speed")`).
- **Reads of an object** (`game.get(path)`): name, type, visible, position, rotation, scale (local, three.js's own
  units and axes: y up, -z forward), world_position and userData; `game.get(path, "material.color")` reads deeper.
  `game.to_kit(value)` turns a position into the kit's frame (`kit = 100 * (-z, x, y)`). Everything else the kit gives
  (`game.loc`, `game.bounds`, `game.pose`, `game.view`) is in the kit's frame already.
- **There is no character.** `game.pose()` is the camera's (the one the page drew with last): its place and where it
  looks. A game's "player" is whatever its code moves (a submarine, a cursor, a paddle): find it in the codex and read
  it with `game.loc(path)` or what the Slice exposes. `game.request("move")` doesn't exist: play with the page's keys
  and mouse.
- **Input**: keys are Unreal names as everywhere (W, SpaceBar, Up, LeftShift, LeftMouseButton, MouseX...) or the DOM's
  own codes (KeyW, ArrowUp, Space); they reach the page as a player's keyboard events. `game.pointer(screen_x=,
  screen_y=)` or `game.pointer(object=path)` moves the mouse there; a click is then `game.press("LeftMouseButton")`.
  Pointer lock is stood in for: the page is told it holds it, and the mouse's movementX/Y still reach it.
- **Research**: `game.call("page", "eval", args=["<JavaScript expression>"])` evaluates JavaScript in the page and
  answers its value (JSON). Use it to learn, never to play: a harness plays through inputs.
- `game.restart()` loads the page afresh (its state from scratch). There are no levels: the page is the level.
