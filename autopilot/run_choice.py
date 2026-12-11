"""The agent and model a run plays with, as the plugins' run box offers and remembers them. Every list and label the
run box shows comes from here: the account frame and the runs only ask this module.

    run_choices   the account frame's {"agents": [{"id", "label", "models": [{"id", "label"}]}],
                  "chosen": {"agent", "model"} | null, "command_line"?: true}: the Coding Agents that can play here,
                  each with the models it can play, and the pair the run box starts on (the one remembered, else the
                  setup's agent and the environment's model; "command_line" when serve's --model set it, so a plugin
                  that keeps a pick of its own per project starts on "chosen" then). Not offered to Aura's own plugin
                  (a link whose mode is aura_verification)
    run_choice    save_preferences' {"agent", "model"}: one of the pairs offered, remembered for the machine
                  (preferences.json "run_choice", one per way runs go: "aura" and "own_keys"), so every editor and
                  every project starts on it (except where a plugin keeps a pick of its own: the Unreal, Unity, Godot
                  and Roblox plugins keep one per project and send none here). The first-run setup's AUTOPILOT_AGENT
                  in autopilot.env is left as it is

Signed in to Aura, the run box offers Aura's chat models once Aura says them (GET /api/autopilot/models, asked by
account.py in the background): run_choices then also has "models", Aura's list in its order (Auto first when listed),
each {"id": Aura's chat key, "label", "agents": the ids that play it here, "playable", "cost_multiplier"?, "reason"?
(why it can't be picked)}, and "agents" holds only the pairs that can be picked. A picked pair is asked of Aura as that
model's key; what plays is still the agent and model Aura answers with (aura.py), never one the list names. With no
list (an older Aura, 503, any failure) the run box offers today's one item.

A run the tab starts with the user's own keys plays the start frame's run "agent" and "model" when they can play here,
else serve's --model (with AUTOPILOT_AGENT), else the pair remembered, else as before (AUTOPILOT_AGENT and
AUTOPILOT_MODEL). Through Aura, Aura names the agent and model, as before.
"""

import importlib.util
import os

from . import agents, aura

AGENT_LABELS = {"opencode": "OpenCode", "claude": "Claude Code", "codex": "Codex"}
MODEL_LABELS = {"claude-opus-5-5": "Claude Opus 5.5", "anthropic/claude-opus-5.5": "Claude Opus 5.5",
                "gpt-6.1-sol": "GPT-6.1 Sol", "deepseek-v4-pro": "DeepSeek V4 Pro", "gemini-4-argon": "Gemini 4 Argon"}
AUTO = "auto"  # Aura's Auto (its key in the chat's list): Aura picks the model, and so the agent, for each run
MAX_LISTED = 200  # models kept from Aura's list, at most
GREYED = "not available for Autopilot runs yet"  # (the route's playable: false)
AURA, OWN_KEYS = "aura", "own_keys"  # (the remembered pairs' keys: one per way runs go)
_cli_model = None  # serve's --model (started_with): the model the run box starts on, before AUTOPILOT_MODEL


def started_with(model):
    """Note serve's --model: the model the run box starts on until one is picked."""
    global _cli_model
    _cli_model = (model or "").strip() or None


def claude_ready():
    """Whether Claude Code can run here: the claude extra (the Claude Agent SDK) is installed."""
    return importlib.util.find_spec("claude_agent_sdk") is not None


def offered(link):
    """Whether the plugin on `link` is offered the run box's choices: every plugin but Aura's own, whose connection says
    aura_verification (a standalone plugin on the Aura app's agent service, "Use with Aura", says none)."""
    return link is not None and getattr(link, "mode", None) != aura.AURA_VERIFICATION


def slot(through_aura):
    """Which remembered pair applies: the one for runs through Aura, or the one for the user's own keys (signing in or
    out keeps the other)."""
    return AURA if through_aura else OWN_KEYS


def _setting(saved, name):
    return (saved.get(name) or os.environ.get(name) or "").strip()


def models(agent, provider, saved=None):
    """The models `agent` can play on `provider`, as [{"id", "label"}]: the environment's model first when one is set
    (serve's --model, AUTOPILOT_MODEL), then the provider's own (agents/session.py MODELS). The same for every agent
    for now: `agent` is where each agent's own list of models will be read."""
    from .agents.session import MODELS

    saved = {} if saved is None else saved
    ids = [_cli_model, _setting(saved, "AUTOPILOT_MODEL"), MODELS.get(provider) or MODELS["anthropic"]]
    return [{"id": m, "label": MODEL_LABELS.get(m, m)} for m in dict.fromkeys(filter(None, ids))]


def _has_key(agent, provider, saved):
    """Whether `agent` has what it plays with: a key for `provider`, saved (autopilot.env) or in the environment, and
    for Codex its own CODEX_API_KEY too (agents/codex.py api_key). Claude Code needs none: with no Anthropic key it
    plays on the user's own Claude Code sign-in (agents/claude_code.py _env keeps the user's Claude Code config then),
    so it is offered whenever it can run here (_can_play: claude_ready, the run's own import of the Claude Agent SDK);
    the sign-in itself is not checked, as a run doesn't check it either."""
    from . import account

    if agent == "claude":
        return True
    names = tuple(account.llm_keys(provider)) + (("CODEX_API_KEY",) if agent == "codex" else ())
    return any(_setting(saved, name) for name in names)


def _short(value, most=80):
    text = str(value)
    return text if len(text) <= most else text[:most] + "..."


def _can_play(agent, provider, saved):
    """Whether `agent` can play with the setup's key (its provider's) on this machine."""
    from .agents import opencode

    if agent == "claude":  # (Anthropic's keys only)
        return provider == "anthropic" and claude_ready()
    if agent == "codex":  # (OpenAI's keys only)
        return provider == "openai" and aura.codex_ready()
    # OpenCode plays its own provider (AUTOPILOT_OPENCODE_PROVIDER): offered when that is the key's
    return (_setting(saved, "AUTOPILOT_OPENCODE_PROVIDER").lower() or opencode.DEFAULT_PROVIDER) == provider \
        and aura.bun_ready()


def aura_list(data):
    """GET /api/autopilot/models' answer ({"models": [{key, displayName?, costMultiplier?, agents, playable}]}) as kept:
    [{"key", "label", "agents", "playable", "cost_multiplier"?}] in Aura's order, each field checked (an entry without
    a usable key is left out, an agent this brain doesn't have is dropped); None when it holds no model."""
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return None
    kept = {}
    for m in data["models"][:MAX_LISTED]:
        key = m.get("key") if isinstance(m, dict) else None
        if not isinstance(key, str) or not key.strip() or len(key.strip()) > aura.MAX_MODEL or key.strip() in kept:
            continue
        label = m.get("displayName")
        named = m.get("agents") if isinstance(m.get("agents"), list) else []
        entry = {"key": key.strip(), "label": _short(label.strip()) if isinstance(label, str) and label.strip()
                 else key.strip(), "agents": list(dict.fromkeys(a for a in named if a in aura.AGENTS)),
                 "playable": m.get("playable") is True}
        cost = m.get("costMultiplier")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and 0 <= cost < 1e6:
            entry["cost_multiplier"] = cost
        kept[entry["key"]] = entry
    return list(kept.values()) or None


def _plays_here(agent):
    """The agent that plays here a run Aura answers with `agent` (aura.playable's rule): OpenCode for Codex when the
    codex extra isn't installed; None when OpenCode would and there is no Bun."""
    if agent == "codex" and not aura.codex_ready():
        agent = "opencode"
    if agent == "opencode" and not aura.bun_ready():
        return None
    return agent


def _agents_here(model):
    """The agents offered for one of Aura's models: the one its runs play here (the first Aura lists; a Claude model's
    is Claude Code alone), or for Auto each it may play (Aura's answer for the run decides which)."""
    named = model["agents"] if model["key"] == AUTO else model["agents"][:1]
    return list(dict.fromkeys(filter(None, map(_plays_here, named))))


def _why_not(model):
    if not model["playable"]:
        return GREYED
    if not model["agents"]:
        return "no agent of Autopilot's plays it"
    if model["key"] != AUTO and model["agents"][0] == "codex":
        return "needs Codex or Bun, and neither is installed on this machine"
    return "needs Bun, which isn't installed on this machine"


def _aura_view(link=None):
    """The frame's "models" for Aura's list as last asked for the account `link` is on (account.aura_models), None
    when Aura gave none."""
    from . import account

    listed = account.aura_models(link)
    if not listed:
        return None
    view = []
    for m in listed:
        here = _agents_here(m) if m["playable"] else []
        entry = {"id": m["key"], "label": m["label"], "agents": here, "playable": bool(here)}
        if "cost_multiplier" in m:
            entry["cost_multiplier"] = m["cost_multiplier"]
        if not here:
            entry["reason"] = _why_not(m)
        view.append(entry)
    return view


def _by_agent(view):
    """The frame's "agents" for Aura's list: each agent with the models it plays here, in Aura's order."""
    found = {}
    for m in view:
        for name in m["agents"]:
            found.setdefault(name, []).append({"id": m["id"], "label": m["label"], **(
                {"cost_multiplier": m["cost_multiplier"]} if "cost_multiplier" in m else {}), **(
                {"own": True} if m.get("own") else {})})
    return [{"id": name, "label": AGENT_LABELS.get(name, name), "models": listed} for name, listed in found.items()]


def aura_menu(link=None):
    """With Aura's list for the account `link` is on: the run box's {"agents", "models", "chosen"} through Aura, else
    None. What the run box lists first and starts on is decided here alone: Autopilot's own model first (_own_item:
    what a run with no model plays, as before the list; told apart from Aura's own Claude models by its label), then
    Aura's chat models in Aura's order. It starts as without the list: on serve's --model, else the last pick when it
    is still offered, else on Autopilot's own model, so a user who never picks asks Aura for no model, as before.
    Autopilot's own entry is told apart by what it is, not by its id: it carries "own": true, and so does a pair for
    it ("chosen", a start frame's run, a save), so an own model whose id is also one of Aura's keys (AUTOPILOT_MODEL
    opus-5.5, serve --model auto) is listed beside Aura's entry for that key (picked with "own": false)."""
    view = _aura_view(link)
    if view is None:
        return None
    own = _own_pair()
    label = MODEL_LABELS.get(own["model"], own["model"])
    view = [{"id": own["model"], "label": f"Autopilot's own ({label})", "agents": [own["agent"]], "playable": True,
             "own": True}] + view
    listed, pair = _by_agent(view), remembered(AURA)
    # (one of Aura's entries is checked against Aura's entries alone, as a run checks it: _check_aura)
    if pair is None or explicit_model() or is_own(pair, own) or _check_aura(pair, {"models": view}) is not None:
        pair = own
    return {"agents": listed, "models": view,
            "chosen": {"agent": pair["agent"], "model": pair["model"], "own": is_own(pair, own)}, **_by_flag()}


def is_own(pair, own=None):
    """Whether `pair` ({"agent", "model", "own"?}) is Autopilot's own entry through Aura: its "own" flag when it has
    one, else whether it is the own pair (_own_pair; a pair saved before the flag, or sent by a plugin that doesn't
    send it: the safe reading, which asks Aura for no model)."""
    if isinstance(pair, dict) and isinstance(pair.get("own"), bool):
        return pair["own"]
    own = own or _own_pair()
    return isinstance(pair, dict) and pair.get("agent") == own["agent"] and pair.get("model") == own["model"]


def _own_pair():
    """Through Aura, Autopilot's own pair as the run box offers it: Claude Code on serve's --model, else autopilot.env's
    or the environment's AUTOPILOT_MODEL, else Autopilot's own model (_own_item). Read this one way everywhere."""
    from . import account

    item = _own_item(account.user_settings())
    return {"agent": item["id"], "model": item["models"][0]["id"]}


def _own_item(saved=None):
    """Through Aura with no list: the one pair offered, Claude Code on the one model that plays whatever is picked
    (serve's --model, else AUTOPILOT_MODEL, else Autopilot's own)."""
    return {"id": "claude", "label": AGENT_LABELS["claude"], "models": models("claude", "anthropic", saved)[:1]}


def choices(which, link=None):
    """The run box's agents, each with its models, for the remembered pair `which` (slot()); through Aura, for the
    account `link` is on."""
    from . import account

    saved = account.user_settings()
    if which == AURA and (menu := aura_menu(link)) is not None:  # (Aura's list)
        return menu["agents"]
    if which == AURA:  # (Aura names the agent: with no model picked in its chat, Claude Code on the one model that
        # plays whatever is picked, serve's --model, else AUTOPILOT_MODEL, else Autopilot's own)
        return [_own_item(saved)]
    provider = account.llm_provider(saved)
    return [{"id": name, "label": AGENT_LABELS.get(name, name), "models": models(name, provider, saved)}
            for name in agents.NAMES if _can_play(name, provider, saved) and _has_key(name, provider, saved)]


def check(pair, listed, view=None):
    """Why `pair` ({"agent", "model"}) isn't one of the `listed` choices, or None when it is; `view`: Aura's list
    (aura_menu's "models"), which says why one of its models can't be picked."""
    if not isinstance(pair, dict):
        return "it must be {agent, model}"
    agent, model = pair.get("agent"), pair.get("model")
    if not (isinstance(agent, str) and agent.strip() and isinstance(model, str) and model.strip()):
        return "it needs an agent and a model, both text"
    found = next((a for a in listed if a["id"] == agent.strip()), None)
    if view is not None and (found is None or model.strip() not in [m["id"] for m in found["models"]]):
        return _why_aura(agent.strip(), model.strip(), view)
    if found is None:
        known = ", ".join(a["id"] for a in listed) or "none"
        return f"the agent {_short(agent)} can't play with this machine's setup (agents here: {known})"
    if model.strip() not in [m["id"] for m in found["models"]]:
        return f"{found['label']} can't play the model {_short(model)} here"
    return None


def _why_aura(agent, model, view):
    m = next((m for m in view if m["id"] == model), None)
    if m is None:
        return f"Aura's list has no model {_short(model)} for you"
    if not m["playable"]:
        return f"{m['label']}: {m['reason']}"
    plays = " or ".join(AGENT_LABELS.get(a, a) for a in m["agents"])
    return f"{m['label']} plays with {plays} here, not {AGENT_LABELS.get(agent, _short(agent))}"


def refusal(pair, which, link=None):
    """Why `pair` can't be picked for the remembered pair `which` (through Aura, for the account `link` is on), or
    None."""
    menu = aura_menu(link) if which == AURA else None
    if menu is None:
        return check(pair, choices(which, link))
    if is_own(pair):
        own = _own_pair()
        return None if pair.get("agent") == own["agent"] and pair.get("model") == own["model"] else \
            f"Autopilot's own model here is {_short(own['model'])}"
    return _check_aura(pair, menu)


def _check_aura(pair, menu):
    """Why `pair`, one of Aura's entries (not Autopilot's own), isn't offered in `menu`, or None."""
    view = [m for m in menu["models"] if not m.get("own")]
    return check(pair, _by_agent(view), view)


def remembered(which):
    """The pair remembered for `which`, or None."""
    from . import account

    kept = account.preferences().get("run_choice")
    pair = kept.get(which) if isinstance(kept, dict) else None
    return pair if isinstance(pair, dict) else None


def explicit_model(model=None):
    """The model asked for on the command line, which wins over the remembered pair (not over the run box's pick):
    `model` (serve's --model, for a run), else serve's --model. AUTOPILOT_MODEL is not one: it stays the default, the
    model a user who never picks plays as before and the run box starts on while nothing is remembered."""
    return (model or "").strip() or _cli_model or None


def frame(which, link=None):
    """The account frame's run_choices for the remembered pair `which`: it starts on the run box's last pick, unless
    a model is asked for on the command line (explicit_model): then on that, with the setup's agent, and the frame says
    so ("command_line": true, _by_flag); with nothing remembered, on the setup's agent and its first model (serve's
    --model, else AUTOPILOT_MODEL, else the default)."""
    if which == AURA and (menu := aura_menu(link)) is not None:  # (Aura's list: aura_menu)
        return menu
    listed = choices(which, link)
    pair = remembered(which)
    if pair is not None and not explicit_model() and check(pair, listed) is None:
        return {"agents": listed, "chosen": {"agent": pair["agent"], "model": pair["model"]}}
    if not listed:
        return {"agents": listed, "chosen": None}
    from . import account

    setup = "claude" if which == AURA else account.coding_agent()
    agent = next((a for a in listed if a["id"] == setup), listed[0])
    return {"agents": listed, "chosen": {"agent": agent["id"], "model": agent["models"][0]["id"]}, **_by_flag()}


def _by_flag():
    """The frame's "command_line": true when serve's --model set the pair the run box starts on ("chosen"): a plugin
    that keeps a pick of its own (per project) starts on "chosen" then, as --model wins over a remembered pick. Absent
    otherwise, so a frame without --model is as before."""
    return {"command_line": True} if explicit_model() else {}


def to_save(pair, which, link=None):
    """save_preferences' run_choice as preferences.json changes ({"run_choice": ...}, None), the other way's pair kept;
    (None, why) when it isn't offered. Never autopilot.env: the setup's agent stays the terminal's default."""
    from . import account

    why = refusal(pair, which, link)
    if why:
        return None, why
    kept = account.preferences().get("run_choice")
    kept = dict(kept) if isinstance(kept, dict) else {}
    kept[which] = {"agent": pair["agent"].strip(), "model": pair["model"].strip(),
                   **({"own": pair["own"]} if isinstance(pair.get("own"), bool) else {})}
    return {"run_choice": kept}, None


def for_run(choice, model, link=None):
    """(agent, model) a run with the user's own keys plays: the start frame's pair (`choice`, its run's "agent" and
    "model"; the agent's first model when it names none) when it can play here, else (None, model) when a model is
    asked for on the command line (serve's --model), else the pair remembered, else (None, model): the setup's
    agent (AUTOPILOT_AGENT) and serve's --model, as before. choice None (not a run the
    tab started) or Aura's own plugin: as before. A pair that can't play is said on the link."""
    if choice is None or not offered(link):
        return None, model
    listed = choices(OWN_KEYS)
    tried = []
    agent = choice.get("agent") if isinstance(choice, dict) else None
    agent = agent.strip() if isinstance(agent, str) else agent
    if agent:
        first = next((a["models"][0]["id"] for a in listed if a["id"] == agent), None)
        tried.append(("The run's", {"agent": agent, "model": choice.get("model") or first}))
    # (the order: the run box's pick, then serve's --model, then the remembered pair, then AUTOPILOT_MODEL)
    if remembered(OWN_KEYS) is not None and not explicit_model(model):
        tried.append(("The run box's", remembered(OWN_KEYS)))
    for whose, pair in tried:
        why = check(pair, listed)
        if why is None:
            return pair["agent"].strip(), pair["model"].strip()
        if link is not None and hasattr(link, "status"):
            link.status(f"{whose} agent and model can't play here: {why}")
    return None, model


def for_aura(choice, link=None):
    """The model a run through Aura asks Aura for, from the start frame's run box pair (`choice`, which names an agent
    and a model): that model's key in Aura's list when the pair is offered to the account `link` is on. None
    otherwise, as before the list: a pair with no model; Autopilot's own entry (is_own), silently; a pair while
    Aura gives no list for this account (asked for once more first: account.models_for_run), or one the list doesn't
    offer, said on the link. Aura then plays Autopilot's own model, as for a run with none."""
    agent = choice.get("agent") if isinstance(choice, dict) else None
    agent = agent.strip() if isinstance(agent, str) else agent
    model = choice.get("model") if isinstance(choice, dict) else None
    model = model.strip() if isinstance(model, str) else model
    if not agent or not model or not offered(link):
        return None
    if is_own({"agent": agent, "model": model, **({"own": choice["own"]} if "own" in choice else {})}):
        return None  # (Autopilot's own, with or without the list: what plays with no model, as before)
    if _aura_view(link) is None:  # (none for this account now, or kept too long: asked once more, never a key too old)
        from . import account

        account.models_for_run(link)
    menu = aura_menu(link)
    if menu is None:
        why = "Aura's model list isn't here right now"
    else:
        why = _check_aura({"agent": agent, "model": model}, menu)
        if why is None:
            return model
        why = f"The run's agent and model can't play here: {why}"
    if link is not None and hasattr(link, "status"):
        link.status(f"{why}; Aura plays this run with Claude Code on Autopilot's own model")
    return None


def aura_said(choice, key, run):
    """What the user is told when Aura plays a run box's pick (`key`, asked of Aura) otherwise: `run` the aura.Run
    started (its agent is Aura's answer as it plays here; None: Claude Code on Autopilot's own model). Said when it is
    another agent than the one picked, the team's free allowance's (required), or Auto's pick; None when the pick
    plays as picked, or when aura.playable already said what plays instead (no Bun here)."""
    if not key:
        return None
    agent = getattr(run, "agent", None)
    if agent is None:
        if getattr(run, "named", None) is not None:
            return None  # (aura.playable said it)
        return f"Aura plays this run with Claude Code on Autopilot's own model, not {key}"
    picked = choice.get("agent").strip() if isinstance(choice, dict) and isinstance(choice.get("agent"), str) else None
    if key != AUTO and agent["name"] == picked and not agent.get("required"):
        return None
    why = " (your team's free allowance)" if agent.get("required") else ""
    return f"Aura plays this run with {AGENT_LABELS.get(agent['name'], agent['name'])} on {agent['model']}{why}"
