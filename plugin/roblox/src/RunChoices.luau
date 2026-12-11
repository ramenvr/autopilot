--!strict
-- The run box's Model dropdown, as the Unreal and Godot plugins read it: the account frame's run_choices
-- (autopilot/run_choice.py), the entry the box starts on, and what a run sends. No Roblox API here (tests/RunChoices_Test.luau
-- runs it outside Studio).
local M = {}

-- The most entries kept from one frame.
M.MAX = 250

local function text(v: any): string
	return if type(v) == "string" then v else ""
end

local function texts(v: any): { string }
	local out = {}
	if type(v) == "table" then
		for _, x in ipairs(v) do
			if type(x) == "string" and x ~= "" then
				table.insert(out, x)
			end
		end
	end
	return out
end

local function has(list: { string }, x: string): boolean
	return table.find(list, x) ~= nil
end

-- The account frame's run_choices as the dropdown uses them: { offered, auraList, commandLine, items = {{ agent, agents,
-- model, label, own, playable, reason }}, chosen = { agent, model, own } or nil }. Not offered (no dropdown) without
-- run_choices: an older agent service, or Aura's own plugin's connection. With Aura's list: its entries in its order
-- (Autopilot's own first); else each agent's models ("<model> · <agent>" when more than one agent is offered). Through
-- Aura with no list, the one item is Autopilot's own (its pair asks Aura for no model).
function M.of(account: any): any
	local out: any = { offered = false, auraList = false, commandLine = false, items = {}, chosen = nil }
	local rc = if type(account) == "table" then account.run_choices else nil
	if type(rc) ~= "table" then
		return out
	end
	out.offered = true
	out.commandLine = rc.command_line == true
	out.auraList = type(rc.models) == "table"
	if out.auraList then
		for _, e in ipairs(rc.models) do
			if type(e) == "table" and text(e.id) ~= "" and #out.items < M.MAX then
				local agents = texts(e.agents)
				local label = text(e.label)
				table.insert(out.items, { agent = agents[1] or "", agents = agents, model = e.id,
					label = if label ~= "" then label else e.id, own = e.own == true,
					playable = e.playable == true and #agents > 0, reason = text(e.reason) })
			end
		end
	else
		local agents = {}
		if type(rc.agents) == "table" then
			for _, a in ipairs(rc.agents) do
				if type(a) == "table" then
					table.insert(agents, a)
				end
			end
		end
		for _, a in ipairs(agents) do
			local id = text(a.id)
			if id ~= "" and type(a.models) == "table" then
				for _, m in ipairs(a.models) do
					if type(m) == "table" and text(m.id) ~= "" and #out.items < M.MAX then
						local label = if text(m.label) ~= "" then m.label else m.id
						if #agents > 1 then
							label ..= " · " .. (if text(a.label) ~= "" then a.label else id)
						end
						table.insert(out.items, { agent = id, agents = { id }, model = m.id, label = label,
							own = m.own == true, playable = true, reason = "" })
					end
				end
			end
		end
	end
	if type(rc.chosen) == "table" then
		out.chosen = { agent = text(rc.chosen.agent), model = text(rc.chosen.model), own = rc.chosen.own == true }
	end
	if account.mode == "aura" and not out.auraList then
		for _, item in ipairs(out.items) do
			item.own = true
		end
		if out.chosen then
			out.chosen.own = true
		end
	end
	return out
end

-- A pick as kept ({ agent, model, own }) for an entry.
function M.pickOf(item: any): any
	return { agent = item.agent, model = item.model, own = item.own }
end

-- A pick kept in the settings read back (nil when there is none or it isn't one).
function M.kept(value: any): any
	if type(value) ~= "table" or text(value.agent) == "" or text(value.model) == "" then
		return nil
	end
	return { agent = value.agent, model = value.model, own = value.own == true }
end

-- The entry a pick is (nil: none). Autopilot's own kept is the own entry whatever its id now (as the agent service reads
-- it); the own entry and one of Aura's may share an id: the own flag tells them apart.
function M.find(choices: any, pick: any): number?
	if pick == nil then
		return nil
	end
	for i, item in ipairs(choices.items) do
		local same = (item.own and pick.own) or (item.model == pick.model and item.own == pick.own)
		if item.playable and has(item.agents, pick.agent) and same then
			return i
		end
	end
	return nil
end

-- The entry the box shows (nil: none, no dropdown) and whether this project's pick isn't offered now (Run says so): a
-- pick made in this run box (pickedHere) or this project's pick, unless serve's --model set where the box starts
-- (commandLine); else the agent service's choice; else the first that can be picked.
function M.start(choices: any, project: any, pickedHere: boolean): (number?, boolean)
	local missing = false
	if project ~= nil and (pickedHere or not choices.commandLine) then
		local found = M.find(choices, project)
		if found then
			return found, false
		end
		missing = true
	end
	local at = M.find(choices, choices.chosen)
	if at == nil then
		for i, item in ipairs(choices.items) do
			if item.playable then
				at = i
				break
			end
		end
	end
	return at, missing
end

-- The start frame's run with the entry shown: its agent and model (Aura's key), and own with Aura's list or for the own
-- entry (the agent service then asks Aura for no model).
function M.addTo(run: any, choices: any, item: any)
	run.agent = item.agent
	run.model = item.model
	if choices.auraList or item.own then
		run.own = item.own
	end
end

-- An entry's words in the list: greyed ones with why.
function M.words(item: any): string
	return if item.playable or item.reason == "" then item.label else item.label .. " (" .. item.reason .. ")"
end

-- Where the list opens, in the dock's pixels from the box's top and bottom, the dock's height and the list's full height:
-- under the box when it fits there, else over it when it fits there (the box sits at a short dock's bottom), else on the
-- side with more room, as tall as that room (the list then scrolls). Returns the list's top and its height.
function M.listPlace(top: number, bottom: number, room: number, list: number, gap: number?): (number, number)
	local g = gap or 2
	local below = math.max(0, room - bottom - g)
	local above = math.max(0, top - g)
	if list <= below then
		return bottom + g, list
	elseif list <= above then
		return top - g - list, list
	elseif below >= above then
		return bottom + g, below
	end
	return top - g - above, above
end

return M
