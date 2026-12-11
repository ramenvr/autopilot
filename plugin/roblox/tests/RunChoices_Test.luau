-- The run box's Model dropdown's logic (src/RunChoices.luau) outside Studio: `lune run plugin/roblox/tests/RunChoices_Test.luau`
-- (tests/test_roblox.py runs it when lune is on PATH). The frames are the agent service's, as the Unreal and Godot tests'.
local RC = require("../src/RunChoices")

local failed, passed = 0, 0
local function check(name: string, ok: boolean)
	if ok then
		passed += 1
		print("PASS  " .. name)
	else
		failed += 1
		print("FAIL  " .. name)
	end
end

local AURA_LIST = { type = "account", mode = "aura", signed_in = true, run_choices = {
	agents = { { id = "claude", label = "Claude Code", models = { { id = "claude-opus-5-5", label = "Autopilot's own (Claude Opus 5.5)", own = true } } } },
	models = {
		{ id = "claude-opus-5-5", label = "Autopilot's own (Claude Opus 5.5)", agents = { "claude" }, playable = true, own = true },
		{ id = "auto", label = "Auto", agents = { "opencode", "claude" }, playable = true },
		{ id = "opus-5.5", label = "Claude Opus 5.5", agents = { "claude" }, playable = true, cost_multiplier = 3 },
		{ id = "gpt-6.1-sol", label = "GPT-6.1 Sol", agents = { "codex" }, playable = true, cost_multiplier = 1.5 },
		{ id = "grok-9", label = "Grok 9", agents = {}, playable = false, reason = "not available for Autopilot runs yet" },
	},
	chosen = { agent = "claude", model = "claude-opus-5-5", own = true } } }
local AURA_ONE_ITEM = { type = "account", mode = "aura", signed_in = true, run_choices = {
	agents = { { id = "claude", label = "Claude Code", models = { { id = "claude-opus-5-5", label = "Claude Opus 5.5" } } } },
	chosen = { agent = "claude", model = "claude-opus-5-5" } } }
local OWN_KEYS = { type = "account", mode = "own_keys", run_choices = { agents = {
	{ id = "opencode", label = "OpenCode", models = { { id = "claude-opus-5-5", label = "Claude Opus 5.5" } } },
	{ id = "claude", label = "Claude Code", models = { { id = "claude-opus-5-5", label = "Claude Opus 5.5" } } } },
	chosen = { agent = "claude", model = "claude-opus-5-5" } } }

local function pick(agent: string, model: string, own: boolean?)
	return { agent = agent, model = model, own = own == true }
end

-- read
check("no run_choices: not offered", not RC.of({ type = "account", mode = "own_keys" }).offered)
local aura = RC.of(AURA_LIST)
check("Aura's list, its order, own first", aura.offered and aura.auraList and not aura.commandLine and #aura.items == 5
	and aura.items[1].own and aura.items[1].label == "Autopilot's own (Claude Opus 5.5)")
check("Auto sent with its first agent, all kept", aura.items[2].agent == "opencode" and #aura.items[2].agents == 2)
check("Aura's entries aren't own; greyed with why", not aura.items[3].own and not aura.items[5].playable
	and aura.items[5].reason == "not available for Autopilot runs yet"
	and RC.words(aura.items[5]) == "Grok 9 (not available for Autopilot runs yet)")
check("chosen own", aura.chosen.own == true)
local one = RC.of(AURA_ONE_ITEM)
check("through Aura with no list, the one item is own", not one.auraList and #one.items == 1 and one.items[1].own and one.chosen.own)
local own = RC.of(OWN_KEYS)
check("own keys, labelled with the agent, never own", #own.items == 2 and own.items[1].label == "Claude Opus 5.5 · OpenCode"
	and not own.items[1].own and not own.chosen.own)
check("command_line read", RC.of({ mode = "own_keys", run_choices = { agents = {}, command_line = true } }).commandLine)
local many = { { label = "no id" } }
for i = 0, RC.MAX + 9 do
	table.insert(many, { id = "m" .. i, agents = { "claude" }, playable = true })
end
local cut = RC.of({ mode = "aura", run_choices = { agents = {}, models = many } })
check("a list too long is cut, no id skipped, no chosen", #cut.items == RC.MAX and cut.items[1].model == "m0" and cut.chosen == nil)

-- where the box starts
local at, missing = RC.start(aura, nil, false)
check("no project pick: chosen (own)", at == 1 and not missing)
check("this project's pick", (RC.start(aura, pick("claude", "opus-5.5"), false)) == 3)
check("Auto by any of its agents", (RC.start(aura, pick("claude", "auto"), false)) == 2)
check("own and one of Aura's with one id told apart", RC.find(aura, pick("claude", "claude-opus-5-5", false)) == nil)
at, missing = RC.start(aura, pick("opencode", "grok-9"), false)
check("a greyed one is never started on (missing)", at == 1 and missing)
at, missing = RC.start(aura, pick("opencode", "gone-model"), false)
check("not listed now: chosen, missing", at == 1 and missing)
at, missing = RC.start(one, pick("claude", "opus-5.5"), false)
check("before the list: own, missing", at == 1 and missing)
at, missing = RC.start(aura, RC.pickOf(one.items[1]), false)
check("own kept before the list is own with it", at == 1 and not missing)
at, missing = RC.start(aura, pick("claude", "an-older-own-id", true), false)
check("own kept, another id now: own, not missing", at == 1 and not missing)
at, missing = RC.start(one, pick("claude", "claude-opus-5-5", false), false)
check("an Aura key with own's id kept, no list: own shown, missing", at == 1 and missing)
local flagged = RC.of(AURA_LIST)
flagged.commandLine = true
at, missing = RC.start(flagged, pick("claude", "opus-5.5"), false)
check("--model over this project's pick", at == 1 and not missing)
check("the run box's pick over --model", (RC.start(flagged, pick("claude", "opus-5.5"), true)) == 3)
check("own keys: chosen", (RC.start(own, nil, false)) == 2)
check("own keys: the agent counts", (RC.start(own, pick("opencode", "claude-opus-5-5"), false)) == 1)
at, missing = RC.start(own, pick("codex", "gpt-6.1-sol"), false)
check("own keys: an agent not offered: chosen, missing", at == 2 and missing)
check("nothing to pick", (RC.start({ offered = true, auraList = false, commandLine = false, items = {} }, nil, false)) == nil)

-- what a run sends
local run: any = { kind = "auto" }
RC.addTo(run, aura, aura.items[3])
check("run: agent, Aura's key, own false with the list", run.agent == "claude" and run.model == "opus-5.5" and run.own == false)
run = {}
RC.addTo(run, own, own.items[1])
check("run: own keys, no own field", run.agent == "opencode" and run.own == nil)
run = {}
RC.addTo(run, one, one.items[1])
check("run: no list, own sent", run.own == true)
local back = RC.kept({ agent = "claude", model = "x", own = true })
check("a kept pick read back, junk read as none", back.agent == "claude" and back.own == true and RC.kept("junk") == nil
	and RC.kept({ agent = "claude" }) == nil)

-- where the list opens (B-10: the box sits at the dock's bottom; a short dock cut the list under it). In the dock's
-- pixels: the box's top and bottom, the dock's height, the list's height; back: the list's top and its height
local y, h = RC.listPlace(100, 128, 600, 148)
check("list: room under the box, opens under it, whole", y == 130 and h == 148)
y, h = RC.listPlace(200, 228, 260, 148)
check("list: no room under the box (a short dock), opens over it, whole", y == 50 and h == 148 and y + h == 198)
y, h = RC.listPlace(60, 88, 140, 148)
check("list: room on neither side, on the side with more (over), as tall as it (it scrolls)", y == 0 and h == 58)
y, h = RC.listPlace(20, 48, 160, 148)
check("list: room on neither side, more under: under, as tall as that", y == 50 and h == 110 and y + h == 160)

print(string.format("\n%d/%d checks passed", passed, passed + failed))
if failed > 0 then
	error("run choices: " .. failed .. " failed")
end
