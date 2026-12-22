# Web engine test pages

Three small three.js pages for the web engine's tests (`tests/test_web.py`, `tests/test_web_connector.py`, `tests/test_web_browser.py`):

| Folder | What it is | What the tests check |
| --- | --- | --- |
| `fx-submarine` | a submarine steered with keys (W/S thrust, arrows pitch, A/D yaw, Q/E roll) | holding W speeds it up and it coasts after; a held key whose lease ends is let go |
| `fx-wfc` | a dungeon generator with a walk mode (the "Walk (F)" button) | the button switches to walk mode and W moves the walker |
| `fx-petals` | a petal field with a settings panel | the counter shows 12 x 400 petals, and the "Cluster count" slider changes it |

Each page imports `three` and `aura-kit` through the import map the connector adds. `_kit/kit.js` is a small stand-in for the Slice kit with only what these pages use (`createScene`, `panel`, `fpsMeter`, `createInput`). Each page's `tests/*.js` are its own playtests, kept as written: the connector doesn't run them, but they are part of the page's code the agent reads.
