"""How this Autopilot runs, as the plugins' first-run setup and Settings page show it, and the Aura sign-in they ask for
(docs/protocol.md, "Account").

    account frame     {"type": "account", "mode": "aura"|"own_keys"|"none", "email"?, "signed_in", "keys": {...},
                      "llm_provider", "share_data", "bill"?, "out_of_credits"?}: sent after every welcome, sign-in,
                      sign-out, run through Aura, and when the plugin asks ("account"). "keys" are the BYOK
                      keys, masked, and "llm_provider" whose LLM key "llm" is ("anthropic" or "openai"). With Aura,
                      "bill" is what Aura billed for Autopilot this billing period ({"usd", "runs", "from", "to"}, or
                      null until Aura says), and "out_of_credits" Aura's words when the team has no credits left for a
                      run ({"message", "url"}: where to add some, when Aura names it), else null. "run_choices": the
                      run box's agents and models and the pair it starts on (autopilot/run_choice.py), on every
                      plugin's frame but Aura's own (a link whose mode is aura_verification); signed in to Aura, Aura's
                      chat models once Aura says them (GET /api/autopilot/models, asked in the background: the frame
                      is sent again when they come)
    bill frame        {"type": "bill", "usd", "billed"}: what Aura billed a run, sent before its result
    aura_sign_in      the plugin asks for a sign-in on Aura's website: the browser opens (autopilot/aura_login.py), and
                      the plugin is told "waiting" (with the page's url), then "signed_in" or "error". With
                      "another_account": true (the plugins' "Use another account", sent after aura_sign_out), Aura's
                      page is asked to let the user pick the account (prompt=select_account) rather than go on with
                      the one the browser is signed in to; an older agent service ignores the field
    aura_sign_in_cancel, aura_sign_out
    save_setup        {"type": "save_setup", "access": "aura"|"own_keys", "share", "coding_agent", "llm_provider",
                      "keys": {"decision"?, "llm"?}}: the first-run setup's choices, from a plugin that can't write the
                      files below itself (Roblox Studio's plugins have no file access), saved here as the other
                      plugins save them; answered {"type": "setup_saved", "ok", "message"?}, then the account frame.
                      Only from this machine. Saved credentials and access mode apply before the next run;
                      saving and reporting them never changes an active run's environment
    save_preferences  {"type": "save_preferences", "share"?: bool, "run_choice"?: {"agent", "model"}}: explicitly
                      change the saved sharing preference, or the run box's agent and model (one of the account
                      frame's "run_choices", remembered for the machine: autopilot/run_choice.py), from a local editor;
                      at least one of the two, and nothing is saved when either is refused. Answered
                      {"type": "preferences_saved", "ok", "message"?}, then account

The plugin never holds Aura's tokens: the sign-in is this agent service's, kept for the computer
(Autopilot/aura-session.json), so every editor's Autopilot and every `autopilot serve` use it.

Which way runs go is the first-run setup's choice (Autopilot/preferences.json "access"), read before every run:
"aura" sends them through Aura (autopilot/aura.py) unless Autopilot was started with AUTOPILOT_AURA_URL or --aura, which
always does.
"""

import hashlib
import json
import os
import re
import threading
import time

import requests

from . import aura, aura_login, bridge

PREFERENCES = "preferences.json"
USER_ENV = "autopilot.env"  # the BYOK keys (and settings) the first-run setup saved, for the agent service
_from_user_env = {}  # what load_user_settings last set from it
BILL_SECONDS = 60.0  # how long the period's bill is told as last asked before Aura is asked again
BILL_TIMEOUT = 10.0
# (with it, "credits": Aura's out-of-credits words for that server's account, None while it has credits or until known)
_bill = {"value": None, "at": 0.0, "server": None, "asking": False, "credits": None}
_bill_lock = threading.Lock()
# Aura's chat model list for the run box (GET /api/autopilot/models, autopilot/run_choice.py), kept for the account it
# was asked for (account_of) and shown to no other: asked again after MODELS_SECONDS, or MODELS_RETRY_SECONDS after
# Aura gave none (503, a timeout...); a list kept over such a failure is shown at most MODELS_KEEP_SECONDS after Aura
# gave it (a busy deploy rides through; a plan or flag changed since is not shown for long). A server without the route
# (404, an older Aura) is asked again only after MODELS_MISSING_SECONDS (the route may ship while this one runs)
MODELS_SECONDS = 600.0
MODELS_RETRY_SECONDS = 300.0
MODELS_KEEP_SECONDS = 1800.0
MODELS_MISSING_SECONDS = 6 * 3600.0
MODELS_TIMEOUT = 10.0
# Before a kept list is shown in an account frame, the Aura app on this machine is asked who is signed in (account_of):
# briefly, so a hung app never holds the serve loop for long, and once for the frames of a burst (the answer is reused
# APP_CHECK_SECONDS). An app that doesn't answer in time (it asks Supabase on every ask) keeps its last answer for that
# frame; one that is gone (nothing listens) is no one
APP_CHECK_TIMEOUT = 0.25
APP_CHECK_SECONDS = 1.0
_app_seen = {"fingerprint": None, "at": None}
_clock = time.time


def fresh_models():
    """The model list's state before Aura is asked: "value" the list (None: none), "who" the account it is for
    (account_of), "at" when Aura gave it; "asked_for" the account last asked for, again from "next"; "generation"
    raised by forget_models (an answer asked for before is dropped); "missing" the servers without the route, each
    with when Aura said so (_without_route)."""
    return {"value": None, "who": None, "at": 0.0, "asked_for": None, "next": 0.0, "asking": False, "generation": 0,
            "missing": {}}


_models = fresh_models()
_from_preferences = False  # AUTOPILOT_AURA_URL was set here from the setup's choice (so it can be taken back)
# Whether Aura was chosen when Autopilot started (AUTOPILOT_AURA_URL or --aura): kept whatever the setup says
_fixed = None


def _preferences_path():
    return bridge.brain_file(PREFERENCES)


def preferences():
    """The first-run setup's choices ({} when there are none)."""
    try:
        with open(_preferences_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def chose_aura():
    """Whether the user chose, in a plugin's first-run setup, to run Autopilot through Aura."""
    return preferences().get("access") == "aura"


def fix_at_start():
    """Note whether runs go through Aura whatever the setup says (AUTOPILOT_AURA_URL set, or --aura given)."""
    global _fixed
    _fixed = aura.enabled()


def follow_preferences():
    """Before each run: through Aura when the setup says so, else not (unless fixed at start)."""
    global _from_preferences
    if _fixed:
        return
    if chose_aura():
        if not aura.enabled():
            os.environ["AUTOPILOT_AURA_URL"] = aura.default_url()
            _from_preferences = True
    elif _from_preferences:
        os.environ.pop("AUTOPILOT_AURA_URL", None)
        _from_preferences = False


def _user_env_path():
    return bridge.brain_file(USER_ENV)


def user_settings():
    """The keys and settings the plugins' first-run setup saved (Autopilot/autopilot.env; an empty value is none)."""
    from dotenv import dotenv_values

    try:
        return {k: v for k, v in dotenv_values(_user_env_path()).items() if v}
    except (OSError, ValueError):
        return {}


DOWNLOAD_SETTINGS = "download-settings.env"  # what the download installed last carried (its settings.env)
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def apply_download_settings(carried):
    """The downloads' installer, once it has installed the wheel: the settings the download carries (carried: the
    settings.env beside the installer, e.g. the Aura server it was built for; none when it isn't there) go into
    autopilot.env over what it says, and those an earlier download carried that this one doesn't are taken out again,
    unless they were changed since. What it carried is kept (Autopilot/download-settings.env) for the next one."""
    from dotenv import dotenv_values

    new = {k: v for k, v in dotenv_values(carried).items() if v} if os.path.exists(carried) else {}
    path = _user_env_path()
    record = os.path.join(os.path.dirname(path), DOWNLOAD_SETTINGS)
    old = dotenv_values(record) if os.path.exists(record) else {}
    now = dotenv_values(path) if os.path.exists(path) else {}
    drop = set(new) | {k for k, v in old.items() if k not in new and now.get(k) == v}
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = [line.rstrip("\r\n") for line in f]
    kept = [line for line in lines if not ((m := _ENV_LINE.match(line)) and m.group(1) in drop)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if new or kept != lines:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{line}\n" for line in kept + [f"{k}={v}" for k, v in new.items()])
        if os.name != "nt":
            os.chmod(path, 0o600)
    if new:
        with open(record, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{k}={v}\n" for k, v in new.items())
    elif os.path.exists(record):
        os.remove(record)


def load_user_settings():
    """Before every run (never during one: a run through Aura has its own keys set): autopilot.env's keys and settings,
    over the environment Autopilot was started with (the setup is where the user chose them; an editor's environment
    may hold keys of its own). One changed or removed there since the last run is changed or removed here too."""
    values = user_settings()
    for k, v in _from_user_env.items():
        if k not in values and os.environ.get(k) == v:
            os.environ.pop(k, None)
    os.environ.update(values)
    _from_user_env.clear()
    _from_user_env.update(values)


def server():
    """The Aura server sign-ins are for."""
    return aura.api_url() or aura.default_url()


def masked(value):
    value = (value or "").strip()
    return f"••••{value[-4:]}" if len(value) >= 8 else None


def fetch_bill(link=None, http=requests):
    """What Aura billed for Autopilot this billing period (GET /api/autopilot/usage): {"usd", "runs", "from", "to"};
    None when signed out or Aura didn't say. Each session in turn, as a run's (aura.session_tokens)."""
    for token in aura.session_tokens(link, None, http, server()):
        try:
            r = http.get(f"{server().rstrip('/')}/api/autopilot/usage", headers={"Authorization": f"Bearer {token}"},
                         timeout=BILL_TIMEOUT)
            if r.status_code == 401:
                continue
            data = r.json() if r.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return None
        break
    else:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("usd"), (int, float)):
        return None
    return {"usd": round(float(data["usd"]), 6), "runs": int(data.get("runs") or 0), "from": data.get("from"),
            "to": data.get("to")}


def fetch_models(link=None, http=requests):
    """Aura's chat model list for the signed-in user (GET /api/autopilot/models), each session in turn as the bill's:
    ("ok", the list, run_choice.aura_list's), ("missing", why) when this Aura server has no such route (404: an older
    one), ("refused", why) when there is no session Aura takes (signed out, 401), ("later", why) for anything else
    (503, a timeout, an answer it can't read). No app version is sent: the list is the one a current Aura app's chat
    offers."""
    from . import run_choice

    status, base = None, server().rstrip("/")
    for token in aura.session_tokens(link, None, http, base):
        try:
            r = http.get(f"{base}/api/autopilot/models", headers={"Authorization": f"Bearer {token}"},
                         timeout=MODELS_TIMEOUT)
        except (requests.RequestException, OSError, ValueError) as e:
            return "later", f"Aura couldn't be reached ({type(e).__name__})"
        status = r.status_code
        if status != 401:
            break
    else:
        return "refused", "signed out" if status is None else "Aura took no session (HTTP 401)"
    if status == 404:
        return "missing", "this Aura server has none (HTTP 404)"
    if status != 200:
        return "later", f"HTTP {status}"
    try:
        data = r.json()
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("models") == []:
        return "later", "an empty list"
    listed = run_choice.aura_list(data)
    return ("ok", listed) if listed else ("later", "an answer it couldn't read")


def _fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16] if isinstance(text, str) and text else None


class _TimeoutWatch:
    """`http` as aura.client_session uses it, noting whether an ask timed out (an app that is slow, not gone)."""

    def __init__(self, http):
        self.http, self.timed_out = http, False

    def get(self, *args, **kwargs):
        try:
            return self.http.get(*args, **kwargs)
        except requests.Timeout:
            self.timed_out = True
            raise


def _app_fingerprint(http=requests, quick=False):
    """The Aura app's session on this machine, as a fingerprint. quick (an account frame): asked with
    APP_CHECK_TIMEOUT, and the answer of the last APP_CHECK_SECONDS reused; else asked as a run asks it."""
    with _bill_lock:
        seen = dict(_app_seen)
    if quick and seen["at"] is not None and 0 <= _clock() - seen["at"] <= APP_CHECK_SECONDS:
        return seen["fingerprint"]
    watched = _TimeoutWatch(http)
    url, token = aura.client_session(None, watched, timeout=APP_CHECK_TIMEOUT if quick else aura.CLIENT_TIMEOUT)
    fingerprint = _fingerprint(token)
    if quick and url is None and watched.timed_out and seen["at"] is not None:
        fingerprint = seen["fingerprint"]  # (slow, not gone: its last answer stands)
    with _bill_lock:
        _app_seen.update(fingerprint=fingerprint, at=_clock())
    return fingerprint


def account_of(link=None, http=requests, quick=False):
    """Whose Aura account a model list asked for now is, as the sessions it would be asked with (aura.session_tokens'
    order), without asking Aura: the server and the connection's own session when it has one, else the Aura app's and
    the website sign-in's (its email, else its refresh token). Fingerprints only: never a token. Any change (a sign-in
    or sign-out here or in a terminal, the Aura app's account, another server) makes another account. quick: for an
    account frame (_app_fingerprint)."""
    token = getattr(link, "auth_token", None)
    if token:
        return server(), "connection", _fingerprint(token)
    kept = aura_login.saved(server()) or {}
    web = str(kept.get("email") or "").strip().lower() or _fingerprint(kept.get("refresh_token"))
    return server(), _app_fingerprint(http, quick), web


def aura_models(link=None):
    """Aura's chat model list as last asked (run_choice.aura_list's), for the account `link` is on now; None when Aura
    gave none for it, or gave it more than MODELS_KEEP_SECONDS ago (a run start then asks again: models_for_run)."""
    with _bill_lock:
        value, who, at = _models["value"], _models["who"], _models["at"]
    if value is None or _clock() - at > MODELS_KEEP_SECONDS or who != account_of(link, quick=True):
        return None
    return value


def models_for_run(link=None):
    """A run start whose pick needs Aura's list when none is shown for its account (none yet, or kept too long: an
    editor idle for a while): ask Aura for it now, once, with the fetch's own timeout, unless it was asked for this
    account a moment ago (a failure is asked again after MODELS_RETRY_SECONDS, never in a loop). Returns the list or
    None. A list too old to trust is never used for a run: the pick is checked against what Aura says now."""
    with _bill_lock:
        if _models["asking"] or _without_route():
            busy = _models["asking"]
        else:
            busy = None
            _models["asking"] = True
    if busy is None:
        changed = False
        try:
            changed = _ask_models(link)
        except Exception as e:  # noqa: BLE001 (the run starts all the same, on Autopilot's own model)
            print(f"Aura's model list: couldn't be asked for ({type(e).__name__})")
        finally:
            with _bill_lock:
                _models["asking"] = False
        if changed:  # (the run box shows it now, not after the run)
            try:
                link.send(state(link))
            except Exception:
                pass
    elif busy:  # (the background one is out: wait for it, as long as a fetch may take)
        deadline = time.time() + MODELS_TIMEOUT
        while _models["asking"] and time.time() < deadline:
            time.sleep(0.05)
    return aura_models(link)


def _without_route():
    """Whether this Aura server said it has no model list route (404) less than MODELS_MISSING_SECONDS ago (held under
    _bill_lock)."""
    said = _models["missing"].get(server())
    return said is not None and _clock() - said < MODELS_MISSING_SECONDS


def forget_models():
    """Signed in or out here (maybe another user): the list goes, one being asked for is dropped when it comes, and
    the next account frame asks again (a server without the route is not asked)."""
    with _bill_lock:
        _models.update(value=None, who=None, asked_for=None, next=0.0, generation=_models["generation"] + 1)


def out_of_credits_notice(message):
    """The account frame's "out_of_credits" for Aura's refusal words: {"message", "url"}, url the page they name to add
    credits at (None when they name none)."""
    url = re.search(r"https?://\S+", message or "")
    return {"message": message, "url": url.group(0).rstrip(".,;)") if url else None}


def fetch_credits(link=None, http=requests):
    """Whether the signed-in user's team has credits for a run (POST /api/autopilot/validate-access: premium, then the
    free allowance; the check a run starts with, without starting one): (True, None) when it has, (True, the
    out_of_credits notice) when Aura says NO_CREDITS, (False, None) when Aura didn't say (signed out, another refusal,
    not reachable). Each session in turn, as the bill's."""
    for token in aura.session_tokens(link, None, http, server()):
        try:
            r = http.post(f"{server().rstrip('/')}/api/autopilot/validate-access",
                          headers={"Authorization": f"Bearer {token}"}, json={"mode": "playtest"}, timeout=BILL_TIMEOUT)
            if r.status_code == 401:
                continue
            data = r.json() if r.status_code in (200, 402) else None
        except (requests.RequestException, ValueError):
            return False, None
        break
    else:
        return False, None
    if r.status_code == 200 and isinstance(data, dict) and data.get("valid") is True:
        return True, None
    if r.status_code == 402 and isinstance(data, dict) and data.get("code") == "NO_CREDITS":
        return True, out_of_credits_notice(str(data.get("error") or "Your team is out of Aura credits."))
    return False, None


def note_credits(message):
    """What a run Aura started (None: the team has credits) or refused for credits (Aura's words) says, for the next
    account frame: told at once, not a minute later."""
    with _bill_lock:
        if _bill["server"] != server():
            _bill.update(value=None, at=0.0, server=server())
        _bill["credits"] = out_of_credits_notice(message) if message else None


def out_of_credits():
    """Aura's out-of-credits notice as last known (None while the team has credits, or until known)."""
    with _bill_lock:
        return _bill["credits"] if _bill["server"] == server() else None


def bill():
    """The period's bill as last asked (None until asked); stale after BILL_SECONDS or a run (forget_bill)."""
    with _bill_lock:
        return _bill["value"] if _bill["server"] == server() else None


def bill_stale():
    with _bill_lock:
        return _bill["server"] != server() or time.time() - _bill["at"] > BILL_SECONDS


def forget_bill():
    with _bill_lock:
        _bill["at"] = 0.0


def coding_agent(saved=None):
    """The Coding Agent BYOK runs use (autopilot/agents): the setup's AUTOPILOT_AGENT in autopilot.env, else the
    environment's, else the default."""
    from . import agents

    saved = user_settings() if saved is None else saved
    name = (saved.get("AUTOPILOT_AGENT") or os.environ.get("AUTOPILOT_AGENT") or "").strip().lower()
    return name if name in agents.NAMES else agents.DEFAULT


def llm_provider(saved=None):
    """The LLM provider BYOK runs use: Anthropic for Claude Code, OpenAI for Codex, and OpenCode's own
    (AUTOPILOT_OPENCODE_PROVIDER: the setup's in autopilot.env, else the environment's;
    autopilot/agents/opencode.py)."""
    from .agents import opencode

    saved = user_settings() if saved is None else saved
    agent = coding_agent(saved)
    if agent == "claude":
        return "anthropic"  # (Claude Code takes Anthropic's keys only)
    if agent == "codex":
        return "openai"  # (Codex takes OpenAI's keys only)
    name = "AUTOPILOT_OPENCODE_PROVIDER"
    return (saved.get(name) or os.environ.get(name) or "").strip().lower() or opencode.DEFAULT_PROVIDER


def llm_keys(provider):
    """The environment variables the provider's key may be in."""
    from .agents import opencode

    return opencode.PROVIDER_KEYS.get(provider) or (provider.upper().replace("-", "_") + "_API_KEY",)


def through_aura(access=None):
    """Whether runs go through Aura, as the account frame says (access: preferences.json's, read when not given)."""
    access = preferences().get("access") if access is None else access
    return bool(_fixed or (aura.enabled() and not _from_preferences) or access == "aura")


def state(link=None):
    """The account frame; for a plugin's link, with the run box's choices when it is offered them."""
    from . import run_choice

    prefs = preferences()
    access = prefs.get("access")
    saved = user_settings()  # (the next run's keys: the setup's, else the environment's)
    setting = lambda name: saved.get(name) or os.environ.get(name)
    provider = llm_provider(saved)
    frame = {"type": "account", "keys": {"decision": masked(setting("TYPESAFE_API_KEY")),
                                         "llm": masked(next(filter(None, map(setting, llm_keys(provider))), None))},
             "coding_agent": coding_agent(saved), "llm_provider": provider,
             "share_data": prefs.get("share_data") is not False}
    # A kept sign-in is told whatever the mode: the plugin's first-run setup signs in before it records the choice
    kept = aura_login.saved(server())
    if through_aura(access):
        signed_in = bool(kept) or aura.app_running()
        frame.update(mode="aura", signed_in=signed_in, email=(kept or {}).get("email"),
                     bill=bill() if signed_in else None, out_of_credits=out_of_credits() if signed_in else None)
    else:
        mode = "own_keys" if access == "own_keys" or any(frame["keys"].values()) else "none"
        frame.update(mode=mode, signed_in=bool(kept), email=(kept or {}).get("email"))
    if run_choice.offered(link):
        frame["run_choices"] = run_choice.frame(run_choice.slot(frame["mode"] == "aura"), link)
    return frame


def send_state(link):
    """Send the account frame; with Aura, the period's bill and whether the team has credits are asked for in the
    background when stale, and the frame sent again once Aura says (the serve loop never waits on Aura)."""
    frame = state(link)
    try:
        link.send(frame)
    except Exception:
        pass
    if frame["mode"] == "aura" and frame["signed_in"] and bill_stale():
        _refresh_bill(link)
    if "run_choices" in frame and frame["mode"] == "aura" and frame["signed_in"]:
        _refresh_models(link)  # (when stale or for another account; never for Aura's own plugin: it has no run box)


def _refresh_bill(link):
    with _bill_lock:
        if _bill["asking"]:
            return
        _bill["asking"] = True

    def ask():
        changed = False
        try:
            asked_of, value = server(), fetch_bill(link)
            known, credits = fetch_credits(link)
            with _bill_lock:
                if _bill["server"] != asked_of:
                    _bill["credits"] = None
                if known:  # (Aura not saying leaves what it said last)
                    changed = _bill["credits"] != credits
                    _bill["credits"] = credits
                changed = changed or _bill["server"] != asked_of or _bill["value"] != value
                _bill.update(value=value, at=time.time(), server=asked_of)
        finally:
            with _bill_lock:
                _bill["asking"] = False
        if changed:
            try:
                link.send(state(link))
            except Exception:
                pass

    threading.Thread(target=ask, name="aura-bill", daemon=True).start()


def _ask_models(link):
    """Ask Aura for its model list when the one kept is stale or for another account (the caller holds "asking"). An
    answer asked for one account and landing when another is on (a sign-out, a sign-in, the Aura app's account changed
    meanwhile) is dropped, and the account now is asked once. Aura giving none is an everyday state (an older server,
    one busy for a moment): the run box keeps its one item, one log line. Returns whether what the account frame shows
    changed."""
    shown = aura_models(link)
    for _ in range(2):  # (asked again once when the account changed while asking)
        who = account_of(link)
        with _bill_lock:
            if who == _models["asked_for"] and _clock() < _models["next"]:
                break  # (asked a moment ago for this account)
            generation = _models["generation"]
        try:
            kind, value = fetch_models(link) if any(who[1:]) else ("refused", "signed out")
        except Exception as e:  # noqa: BLE001 (a quiet "later", never a dead thread asked again each frame)
            kind, value = "later", f"the fetch failed ({type(e).__name__}: {e})"
        if account_of(link) != who:
            continue
        with _bill_lock:
            if generation != _models["generation"]:  # (signed in or out here while asking)
                continue
            _models.update(asked_for=who, next=_clock() + (MODELS_SECONDS if kind == "ok" else MODELS_RETRY_SECONDS))
            if kind == "ok":
                _models.update(value=value, who=who, at=_clock())
            elif kind == "missing":
                _models["value"] = None
                _models["missing"][who[0]] = _clock()
            elif kind == "refused" or _models["who"] != who:  # (a list is kept over a failure for its own account)
                _models.update(value=None, who=None)
        if kind != "ok":
            print(f"Aura's model list: {value}; the run box offers Autopilot's own model"
                  + (f", and asks again in {MODELS_MISSING_SECONDS / 3600:g} hours" if kind == "missing"
                     else f", and asks again in {MODELS_RETRY_SECONDS / 60:g} minutes"))
        break
    else:
        with _bill_lock:
            _models["next"] = 0.0  # (the account kept changing: the next account frame asks again)
    return aura_models(link) != shown


def _refresh_models(link):
    """_ask_models in the background (the serve loop never waits on Aura); the account frame is sent again once what
    it shows changed."""
    with _bill_lock:
        if _models["asking"] or _without_route():
            return
        _models["asking"] = True

    def ask():
        changed = False
        try:
            changed = _ask_models(link)
        except Exception as e:  # noqa: BLE001 (a read that failed: asked again with the next account frame)
            print(f"Aura's model list: couldn't be asked for ({type(e).__name__}: {e})")
        finally:
            with _bill_lock:
                _models["asking"] = False
        if changed:
            try:
                link.send(state(link))
            except Exception:
                pass

    threading.Thread(target=ask, name="aura-models", daemon=True).start()


class SignIn:
    """The plugin's sign-in requests: one at a time, in a thread of its own (the serve loop keeps reading)."""

    def __init__(self, link):
        self.link = link
        self.cancel = threading.Event()
        self.thread = None
        self.waiting = None  # the "waiting" frame of the sign-in going on, for a plugin that asks again

    def _send(self, **frame):
        frame = {"type": "aura_sign_in", **frame}
        self.waiting = frame if frame.get("state") == "waiting" else None
        try:
            self.link.send(frame)
        except Exception:
            pass

    def start(self, another_account=False):
        """Start a sign-in; one already going is told again (a plugin that lost it: a script reload, a new tab)
        rather than started twice. another_account: the plugin's "Use another account", Aura's page asked to let the
        user pick the account (aura_login.sign_in's choose_account). Returns whether a new one started."""
        if self.thread is not None and self.thread.is_alive():
            if self.waiting:
                try:
                    self.link.send(self.waiting)
                except Exception:
                    pass
            return False
        self.cancel = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(another_account,), name="aura-sign-in", daemon=True)
        self.thread.start()
        return True

    def _run(self, another_account=False):
        def opened(url):
            import webbrowser

            self._send(state="waiting", url=url)
            try:
                return webbrowser.open(url)
            except Exception:
                return False

        try:
            session = aura_login.sign_in(server(), open_browser=opened, say=lambda text: None,
                                         cancelled=self.cancel.is_set, choose_account=another_account)
            forget_models()  # (maybe another user's list)
            self._send(state="signed_in", email=session.get("email"))
        except aura_login.SignInError as e:
            text = str(e)
            reason = ("cancelled" if self.cancel.is_set() else "denied" if "cancelled in the browser" in text
                      else "timeout" if "timed out" in text else "unreachable" if "couldn't be reached" in text
                      else "refused")
            words = {"denied": "Sign-in was cancelled in the browser.",
                     "timeout": "Nothing came back from the browser in 5 minutes.",
                     "unreachable": "Couldn't reach Aura. Check your connection and try again."}
            self._send(state="error", reason=reason, message=words.get(reason, text))
        except Exception as e:  # noqa: BLE001
            self._send(state="error", reason="refused", message=f"The sign-in failed: {type(e).__name__}: {e}")
        send_state(self.link)

    def stop(self):
        self.cancel.set()

    def sign_out(self):
        self.stop()
        aura_login.sign_out(server())
        forget_models()
        send_state(self.link)


# The Coding Agents and OpenCode providers the setup offers (the plugins' first-run setup)
SETUP_AGENTS = ("opencode", "claude", "codex")
SETUP_PROVIDERS = ("anthropic", "openai", "opencode", "openrouter", "deepseek", "google")


def _set_env_lines(path, values):
    """Replace these keys' lines in an env file (adding those it lacks), leaving every other line as it is."""
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            lines = [line.rstrip("\r\n") for line in f]
    kept = [line for line in lines if not ((m := _ENV_LINE.match(line)) and m.group(1) in values)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{line}\n" for line in kept + [f"{k}={v}" for k, v in values.items()])
    if os.name != "nt":
        os.chmod(path, 0o600)


def _save_preferences(changes):
    prefs = {**preferences(), **changes}
    path = _preferences_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(prefs, f, indent=1)
    os.replace(path + ".tmp", path)


def save_setup(frame):
    """Save the first-run setup's choices a plugin sends (save_setup, above): preferences.json (onboarded, share_data,
    access; its other keys kept) and, for BYOK, autopilot.env's AUTOPILOT_AGENT, AUTOPILOT_OPENCODE_PROVIDER (OpenCode
    only) and the keys given (a key not given keeps its line). Returns (ok, why not)."""
    access = frame.get("access")
    if access not in ("aura", "own_keys"):
        return False, "access must be aura or own_keys"
    env = {}
    if access == "own_keys":
        agent = str(frame.get("coding_agent") or "opencode").strip().lower()
        if agent not in SETUP_AGENTS:
            return False, f"unknown coding agent {agent}"
        env["AUTOPILOT_AGENT"] = agent
        provider = {"claude": "anthropic", "codex": "openai"}.get(agent)
        if provider is None:
            provider = str(frame.get("llm_provider") or "anthropic").strip().lower()
            if provider not in SETUP_PROVIDERS:
                return False, f"unknown LLM provider {provider}"
            env["AUTOPILOT_OPENCODE_PROVIDER"] = provider
        keys = frame.get("keys") if isinstance(frame.get("keys"), dict) else {}
        for given, name in ((keys.get("decision"), "TYPESAFE_API_KEY"), (keys.get("llm"), llm_keys(provider)[0])):
            value = str(given or "").strip()
            if value and not re.search(r"[\s'\"#]", value):
                env[name] = value
            elif value:
                return False, f"{name} has spaces or quotes: paste the key alone"
    try:
        if env:
            _set_env_lines(_user_env_path(), env)
        changes = dict(version=1, onboarded=True, access=access)
        if isinstance(frame.get("share"), bool):
            changes["share_data"] = frame["share"]
        _save_preferences(changes)
    except OSError as e:
        return False, f"couldn't write the settings: {e}"
    return True, None


def save_preferences(link, frame):
    """Save what a plugin's save_preferences sends (above): sharing and the run box's choice, both or neither.
    Returns (ok, why not)."""
    from . import run_choice

    changes = {}
    if "share" in frame or "run_choice" not in frame:
        if not isinstance(frame.get("share"), bool):
            return False, "share must be a boolean"
        changes["share_data"] = frame["share"]
    if "run_choice" in frame:
        if not run_choice.offered(link):
            return False, "the run's agent and model are picked in Aura here"
        chosen, why = run_choice.to_save(frame["run_choice"], run_choice.slot(through_aura()), link)
        if why:
            return False, f"run_choice: {why}"
        changes.update(chosen)
    try:
        _save_preferences(changes)
    except OSError as e:
        return False, f"couldn't write the settings: {e}"
    return True, None


def handle(link, frame, sign_in):
    """A plugin frame about the account; returns whether it was one."""
    kind = frame.get("type")
    if kind == "account":
        send_state(link)
    elif kind in ("save_setup", "save_preferences"):
        if getattr(link, "loopback", None) is not True:
            ok, why = False, "the setup is saved only for an editor on this computer"
        elif kind == "save_preferences":
            ok, why = save_preferences(link, frame)
        else:
            ok, why = save_setup(frame)
        if ok and isinstance(frame.get("share"), bool) and getattr(link, "hello", None) is not None:
            link.hello["share"] = frame["share"]
        try:
            reply = "setup_saved" if kind == "save_setup" else "preferences_saved"
            link.send({"type": reply, "ok": ok, **({"message": why} if why else {})})
        except Exception:
            pass
        send_state(link)
    elif kind == "aura_sign_in":
        sign_in.start(another_account=frame.get("another_account") is True)  # (one going already: its waiting frame)
    elif kind == "aura_sign_in_cancel":
        sign_in.stop()
    elif kind == "aura_sign_out":
        sign_in.sign_out()
    else:
        return False
    return True
