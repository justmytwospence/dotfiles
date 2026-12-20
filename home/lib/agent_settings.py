"""Merge logic for the modify_ targets: files that a program rewrites and the repo owns only part of.

chezmoi runs each modify_ script with the live target on stdin and writes whatever it prints.
The repo half of each file is a *.managed.json next to the script (never a target itself).
Everything the program or a host-local installer added survives; the managed keys win, except
in seed_defaults targets, where the live file wins and the managed keys only fill gaps.
When the merge changes nothing, the live text is echoed byte for byte, so chezmoi sees no diff.
"""
import json
import os
import re
import sys

# Hook commands purged from the live files wherever they appear: tools that are gone.
DENY = ("SUPERSET", ".superset/", "moshi-hook", "/.local/bin/worktree\" hook",
        "ORCA_AGENT_HOOK_", "orca-agent-hook-form", "/.orca/agent-hooks/",
        "/plugins/tmux-agents/",
        "save-plan-to-obsidian.sh")  # 2026-11-09: retired plan auto-save
# Interpreters, not hook identities (see _scripts).
_GENERIC = {"sh", "bash", "zsh", "env", "python", "python3", "node", "true"}
HOME = os.path.expanduser("~")


def source_dir():
    path = os.environ.get("CHEZMOI_SOURCE_DIR")
    if path:
        return path
    import subprocess
    return subprocess.run(["chezmoi", "source-path"], capture_output=True, text=True, check=True).stdout.strip()


def load_managed(rel):
    with open(os.path.join(source_dir(), rel)) as handle:
        return json.load(handle)


def run_json(rel, merge):
    """Read the live JSON target from stdin, merge the managed file into it, print the result."""
    text = sys.stdin.read()
    live = json.loads(text) if text.strip() else {}
    merged = merge(live, load_managed(rel))
    if text.strip() and merged == live:
        sys.stdout.write(text)
    else:
        sys.stdout.write(json.dumps(merged, indent=2, ensure_ascii=False) + "\n")


def deep_merge(live, managed, replace=()):
    """Managed keys win, maps merge recursively (except keys in `replace`), live-only keys stay
    where they are."""
    out = dict(live)
    for key, value in managed.items():
        if key.startswith("_"):
            continue
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key not in replace:
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def seed_defaults(live, managed):
    """The live file wins: managed keys only fill in what it lacks (maps recursively), so a value
    set in the program is never reverted."""
    out = dict(live)
    for key, value in managed.items():
        if key.startswith("_"):
            continue
        if key not in out:
            out[key] = value
        elif isinstance(value, dict) and isinstance(out[key], dict):
            out[key] = seed_defaults(out[key], value)
    return out


def _normal(command):
    command = command.replace(HOME, "$HOME").replace("${HOME}", "$HOME")
    return " ".join(command.replace("'", " ").replace('"', " ").split())


def _scripts(command):
    """Basenames of the paths a hook command runs: herdr's installer writes the same
    herdr-agent-state.sh with an absolute path where the repo says $HOME. Either way it is
    the same hook."""
    names = set()
    for token in _normal(command).split():
        if "/" in token:
            name = token.rstrip(";").rsplit("/", 1)[-1]
            if name and name not in _GENERIC:
                names.add(name)
    return names


def merge_hooks(live, managed):
    """Per event: the managed groups, then every live hook the repo does not already have,
    minus the denylisted ones. A live hook is the repo's if its command (with $HOME and
    quoting normalized) or a script it runs matches a managed hook of the same event."""
    out = {}
    for event in list(managed) + [e for e in live if e not in managed]:
        groups = [dict(g) for g in managed.get(event, [])]
        commands = {_normal(h.get("command", "")) for g in groups for h in g.get("hooks", [])}
        scripts = set().union(*[_scripts(h.get("command", "")) for g in groups for h in g.get("hooks", [])] or [set()])
        for group in live.get(event, []):
            keep = []
            for hook in group.get("hooks", []):
                command = hook.get("command", "")
                if any(word in command for word in DENY):
                    continue
                if _normal(command) in commands or _scripts(command) & scripts:
                    continue
                commands.add(_normal(command))
                keep.append(hook)
            if keep:
                groups.append(dict(group, hooks=keep))
        if groups:
            out[event] = groups
    return out


# Maps the repo owns outright: a key dropped or renamed in the managed file goes from the live one.
REPLACE = ("hooks", "modelSettings")


def merge_agent_settings(live, managed):
    """~/.claude/settings.json, ~/.codex/hooks.json."""
    if "hooks" in managed or "hooks" in live:
        managed = dict(managed, hooks=merge_hooks(live.get("hooks", {}), managed.get("hooks", {})))
    merged = deep_merge(live, managed, replace=REPLACE)
    # Claude owns its allow list, but local deny rules must remain effective.
    managed_permissions = managed.get("permissions")
    live_permissions = live.get("permissions")
    if isinstance(managed_permissions, dict) and isinstance(managed_permissions.get("deny"), list):
        live_deny = live_permissions.get("deny", []) if isinstance(live_permissions, dict) else []
        if not isinstance(live_deny, list):
            live_deny = []
        merged["permissions"]["deny"] = list(dict.fromkeys(
            rule for rule in managed_permissions["deny"] + live_deny if isinstance(rule, str)))
    # Claude Code's structured `voice` object replaces the legacy `voiceEnabled` alias.
    if "voice" in managed:
        merged.pop("voiceEnabled", None)
    # CLAUDE_CODE_FORK_SUBAGENT is now on by default everywhere; retire the old pin.
    if isinstance(merged.get("env"), dict) and merged["env"].get("CLAUDE_CODE_FORK_SUBAGENT") == "1":
        merged["env"] = {k: v for k, v in merged["env"].items() if k != "CLAUDE_CODE_FORK_SUBAGENT"}
    return merged


_AGY_FLAT_HOOK_EVENTS = ("SessionStart", "PreInvocation", "PostInvocation", "Stop")
_AGY_GROUPED_HOOK_EVENTS = ("PreToolUse", "PostToolUse")


def _filter_agy_handlers(handlers, commands, scripts):
    keep = []
    for hook in handlers:
        if not isinstance(hook, dict):
            continue
        command = hook.get("command", "")
        if any(word in command for word in DENY):
            continue
        if _normal(command) in commands or _scripts(command) & scripts:
            continue
        commands.add(_normal(command))
        keep.append(hook)
    return keep


def _merge_agy_hook_spec(live_spec, managed_spec):
    out = dict(live_spec)
    for key, value in managed_spec.items():
        if key.startswith("_"):
            continue
        if key in _AGY_FLAT_HOOK_EVENTS or key in _AGY_GROUPED_HOOK_EVENTS:
            continue
        out[key] = value
    events = list(dict.fromkeys(
        [e for e in managed_spec if e in _AGY_FLAT_HOOK_EVENTS or e in _AGY_GROUPED_HOOK_EVENTS]
        + [e for e in live_spec if e in _AGY_FLAT_HOOK_EVENTS or e in _AGY_GROUPED_HOOK_EVENTS]
    ))
    for event in events:
        if event in _AGY_GROUPED_HOOK_EVENTS:
            merged_event = merge_hooks({event: live_spec.get(event, [])},
                                       {event: managed_spec.get(event, [])}).get(event)
            if merged_event:
                out[event] = merged_event
            else:
                out.pop(event, None)
        else:
            handlers = [dict(h) for h in managed_spec.get(event, []) if isinstance(h, dict)]
            commands = {_normal(h.get("command", "")) for h in handlers}
            scripts = set().union(*[_scripts(h.get("command", "")) for h in handlers] or [set()])
            handlers.extend(_filter_agy_handlers(live_spec.get(event, []), commands, scripts))
            if handlers:
                out[event] = handlers
            else:
                out.pop(event, None)
    return out


def merge_agy_hooks(live, managed):
    """~/.gemini/config/hooks.json: top-level keys are named hooks, each holding Antigravity
    lifecycle events (flat handler lists for SessionStart/PreInvocation/PostInvocation/Stop,
    matcher groups for PreToolUse/PostToolUse). Live-only named hooks survive minus DENY
    handlers; managed named hooks fold absolute-path installer copies into portable $HOME."""
    out = {}
    for name in list(managed) + [n for n in live if n not in managed]:
        if name.startswith("_"):
            continue
        live_spec = live.get(name) if isinstance(live.get(name), dict) else {}
        managed_spec = managed.get(name) if isinstance(managed.get(name), dict) else {}
        merged = _merge_agy_hook_spec(live_spec, managed_spec)
        if merged or name in managed:
            out[name] = merged
    return out


def merge_agy_settings(live, managed):
    """~/.gemini/antigravity-cli/settings.json: sparse-persistence-aware merge.
    Managed non-default keys win; keys listed in `_unset` are deleted so agy uses its system
    defaults without fighting sparse normalization on startup. `permissions.{allow,ask,deny}`
    union-merge so interactive TUI 'Always allow' approvals survive; `statusLine` keeps live
    normalization when it already points at the managed command and stays enabled."""
    out = dict(live)
    for key in managed.get("_unset", ()):
        out.pop(key, None)
    for key, value in managed.items():
        if key.startswith("_"):
            continue
        if key == "permissions" and isinstance(value, dict):
            live_perms = out.get("permissions") if isinstance(out.get("permissions"), dict) else {}
            merged_perms = dict(live_perms)
            for list_key in ("allow", "ask", "deny"):
                if list_key not in value:
                    continue
                seen = []
                for item in list(value[list_key]) + list(live_perms.get(list_key) or []):
                    if item not in seen:
                        seen.append(item)
                merged_perms[list_key] = seen
            out["permissions"] = merged_perms
        elif key == "statusLine" and isinstance(value, dict):
            live_sl = out.get("statusLine")
            if (isinstance(live_sl, dict)
                    and live_sl.get("command") == value.get("command")
                    and live_sl.get("enabled", True) is not False):
                out["statusLine"] = live_sl
            else:
                out["statusLine"] = value
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _local_package(entry):
    source = entry if isinstance(entry, str) else entry.get("source", "")
    return source.startswith((".", "/", "~"))


# pi's bash tool runs /bin/bash unless `shellPath` names another. On macOS that is bash 3.2,
# which has no associative arrays: `declare -A` fails and the assignment after it silently
# collapses every key onto index 0, so a script carries on with wrong values.
HOMEBREW_BASH = "/opt/homebrew/bin/bash"


def pi_bash():
    """The bash pi should run on this machine, or None for pi's default. Only a bash that
    exists: pi refuses every command when `shellPath` names a missing file."""
    if sys.platform == "darwin" and os.access(HOMEBREW_BASH, os.X_OK):
        return HOMEBREW_BASH
    return None


def model_family_version(model_id, pattern):
    """Return the numeric version of a full family match, ignoring trailing zeroes."""
    if not isinstance(model_id, str):
        return None
    match = pattern.fullmatch(model_id) if hasattr(pattern, "fullmatch") else re.fullmatch(pattern, model_id)
    if not match or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", match.group("version") or ""):
        return None
    parts = tuple(int(part) for part in match.group("version").split("."))
    while len(parts) > 1 and parts[-1] == 0:
        parts = parts[:-1]
    return parts


def pi_models_store_fingerprint(path):
    import hashlib
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def load_pi_models_store(path):
    """Read last-known provider entries; missing or invalid stores degrade to no candidates."""
    try:
        with open(path) as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("expected a provider object")
        registry, diagnostics = {}, []
        for provider, entry in data.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("models"), list):
                diagnostics.append("invalid catalog provider %s" % provider)
                continue
            registry[provider] = entry["models"]
        return registry, diagnostics
    except (OSError, ValueError, UnicodeError) as error:
        return {}, ["cannot read Pi catalog %s: %s" % (path, error)]


def resolve_pi_enabled_models(baseline, live, families, registry):
    """Resolve managed family slots against physical chat entries, retaining a no-downgrade floor."""
    if not isinstance(baseline, list) or not all(isinstance(x, str) for x in baseline):
        raise ValueError("enabledModels must be a list of strings")
    if not isinstance(families, dict) or type(families.get("version")) is not int or families["version"] != 1 or not isinstance(families.get("families"), list):
        raise ValueError("invalid enabled model family metadata")
    rules = []
    for spec in families["families"]:
        if not isinstance(spec, dict) or not isinstance(spec.get("provider"), str) or not spec["provider"] or "/" in spec["provider"] or not isinstance(spec.get("pattern"), str):
            raise ValueError("invalid enabled model family")
        try:
            pattern = re.compile(spec["pattern"])
        except re.error as error:
            raise ValueError("invalid model family pattern: %s" % error) from error
        if "version" not in pattern.groupindex:
            raise ValueError("model family pattern requires named version")
        rules.append((spec["provider"], pattern))
    live = live if isinstance(live, list) else []
    registry = registry if isinstance(registry, dict) else {}
    def matches(value):
        if not isinstance(value, str) or value.count("/") != 1:
            return []
        provider, model = value.split("/", 1)
        return [(i, version) for i, (p, pattern) in enumerate(rules)
                if p == provider and (version := model_family_version(model, pattern)) is not None]
    candidates = []
    for provider, models in registry.items():
        if not isinstance(models, list):
            continue
        for entry in models:
            if not isinstance(entry, dict) or entry.get("type", "chat") != "chat" or entry.get("api") == "pi-virtual" or entry.get("provider", provider) != provider:
                continue
            model = entry.get("id")
            if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model):
                candidates.append(provider + "/" + model)
    for value in baseline + live + candidates:
        if len(matches(value)) > 1:
            raise ValueError("overlapping model family selectors: %s" % value)
    slots = []
    for i in range(len(rules)):
        indexes = [j for j, value in enumerate(baseline) if any(k == i for k, _ in matches(value))]
        if len(indexes) != 1:
            raise ValueError("each model family requires exactly one baseline slot")
        slots.append(indexes[0])
    out, diagnostics = list(baseline), []
    for i, slot in enumerate(slots):
        floor = baseline[slot]
        floor_version = matches(floor)[0][1]
        for value in live:
            found = matches(value)
            if found and found[0][0] == i and found[0][1] >= floor_version:
                floor, floor_version = value, found[0][1]
        eligible = {value: matches(value)[0][1] for value in candidates if matches(value) and matches(value)[0][0] == i}
        newest = max([floor_version] + list(eligible.values()))
        if newest == floor_version:
            out[slot] = floor
        else:
            best = sorted(value for value, version in eligible.items() if version == newest)
            if len(best) == 1:
                out[slot] = best[0]
            else:
                diagnostics.append("ambiguous latest model family %s: %s; retaining %s" % (rules[i][0], ', '.join(best), floor))
                out[slot] = floor
    return out, diagnostics


def _pi_diagnostics(diagnostics):
    for message in diagnostics:
        print("pi models: " + message, file=sys.stderr)


def converge_pi_enabled_models(settings_path, managed_path, registry_path):
    import stat
    import tempfile
    with open(managed_path) as handle:
        managed = json.load(handle)
    if not os.path.exists(settings_path):
        _pi_diagnostics(["settings missing; ordinary managed target will bootstrap it"])
        return False
    with open(settings_path) as handle:
        live = json.load(handle)
    registry, diagnostics = load_pi_models_store(registry_path)
    selected, notes = resolve_pi_enabled_models(managed["enabledModels"], live.get("enabledModels"), managed["_enabledModelFamilies"], registry)
    _pi_diagnostics(diagnostics + notes)
    if live.get("enabledModels") == selected:
        return False
    live["enabledModels"] = selected
    directory = os.path.dirname(settings_path) or "."
    fd, temp = tempfile.mkstemp(prefix=".pi-models-", dir=directory)
    try:
        os.fchmod(fd, stat.S_IMODE(os.stat(settings_path).st_mode))
        with os.fdopen(fd, "w") as handle:
            json.dump(live, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temp, settings_path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return True


def merge_pi_settings(live, managed, bash=None, *, registry=None):
    """~/.pi/agent/settings.json: managed keys win; pi's own (lastChangelogVersion, deviceId,
    ...) stay. Local-path packages (a checkout under test) survive in `packages`. `bash`
    (`pi_bash()`) becomes `shellPath`; without it a `shellPath` we set is dropped."""
    merged = deep_merge(live, managed)
    if "_enabledModelFamilies" in managed:
        merged["enabledModels"], diagnostics = resolve_pi_enabled_models(
            managed.get("enabledModels"), live.get("enabledModels"), managed["_enabledModelFamilies"], registry)
        _pi_diagnostics(diagnostics)
    if "packages" in managed:
        extra = [p for p in live.get("packages", []) if _local_package(p) and p not in managed["packages"]]
        merged["packages"] = list(managed["packages"]) + extra
    if bash:
        merged["shellPath"] = bash
    elif merged.get("shellPath") == HOMEBREW_BASH:
        del merged["shellPath"]
    return merged


def merge_pi_settings_here(live, managed):
    """merge_pi_settings with this machine's bash."""
    registry = None
    if "_enabledModelFamilies" in managed:
        registry, diagnostics = load_pi_models_store(os.path.join(os.path.expanduser("~"), ".pi/agent/models-store.json"))
        _pi_diagnostics(diagnostics)
    return merge_pi_settings(live, managed, bash=pi_bash(), registry=registry)


MCP_SOURCE = "dot_config/mcp/mcp.managed.json"

# Shared servers that were removed from mcp.managed.json: the merges delete them from the
# live Claude Code and Codex files (pi's and opencode's files are rendered whole). Dropping
# a name from mcp.managed.json alone would leave it behind as unmanaged state.
RETIRED_MCP = ("chrome-devtools", "obsidian", "context7")  # obsidian: 2026-12-04; context7: 2026-12-19


def current_host():
    """This machine's chezmoi .host (CHEZMOI_HOST overrides, for tests)."""
    host = os.environ.get("CHEZMOI_HOST")
    if host is None:
        import subprocess
        host = subprocess.run(["chezmoi", "execute-template", "{{ .host }}"], capture_output=True, text=True, check=True).stdout.strip()
        os.environ["CHEZMOI_HOST"] = host
    return host


def for_host(servers, host):
    """Apply `hosts`: a server limited to other machines is disabled and unscoped here (the same
    rule dot_config/mcp/mcp.json.tmpl applies for pi), and `hosts` itself is dropped."""
    out = {}
    for name, server in servers.items():
        server = dict(server)
        hosts = server.pop("hosts", None)
        if hosts is not None and host not in hosts:
            server["enabled"] = False
            server.pop("projects", None)
            server.pop("repos", None)
        out[name] = server
    return out


def mcp_servers(skip=(), host=None):
    """The shared server set (mcp.managed.json) as this host sees it, minus `skip`."""
    servers = for_host(load_managed(MCP_SOURCE)["mcpServers"], host if host is not None else current_host())
    return {name: server for name, server in servers.items() if name not in skip}


# Project servers: a shared server with "enabled": false plus "projects" (a marker, or a list of
# markers) and/or "repos" (directory names under PROJECTS; "." is PROJECTS itself) is off at user
# level everywhere and switched on, per harness, in each matching repository under PROJECTS, in
# its existing .worktrees/* checkouts and (through an untracked .worktreeinclude) in new ones.
# A checkout that stops matching has the override removed again.
PROJECTS = os.path.join(HOME, "Projects")
HUB = "."
# What each harness reads from a checkout; PiFi copies these into new worktrees.
PROJECT_FILES = (".pi/mcp.json", ".codex/config.toml", ".opencode/opencode.jsonc", ".agents/mcp_config.json")


def _markers(server):
    marker = server.get("projects")
    if not marker:
        return []
    return [marker] if isinstance(marker, str) else list(marker)


def _scoped(server):
    return bool(_markers(server) or server.get("repos"))


def _main_repos():
    """Realpaths of the git repositories directly under PROJECTS."""
    out = []
    if os.path.isdir(PROJECTS):
        for entry in sorted(os.listdir(PROJECTS)):
            repo = os.path.join(PROJECTS, entry)
            if os.path.isdir(os.path.join(repo, ".git")):
                out.append(os.path.realpath(repo))
    return out


def project_servers():
    """{name: [checkout, ...]} for every scoped server: matching repositories under PROJECTS
    (a marker exists in them, or their name is in `repos`), then PROJECTS itself when `repos`
    lists "."."""
    out = {}
    for name, server in mcp_servers().items():
        if not _scoped(server):
            continue
        repos = [r for r in _main_repos()
                 if os.path.basename(r) in (server.get("repos") or [])
                 or any(os.path.exists(os.path.join(r, m)) for m in _markers(server))]
        if HUB in (server.get("repos") or []) and os.path.isdir(PROJECTS):
            repos.append(os.path.realpath(PROJECTS))
        out[name] = repos
    return out


def _worktrees(repo):
    """Realpaths of the linked worktrees in <repo>/.worktrees (their .git is a file)."""
    base = os.path.join(repo, ".worktrees")
    if not os.path.isdir(base):
        return []
    return [os.path.realpath(os.path.join(base, e)) for e in sorted(os.listdir(base))
            if os.path.isfile(os.path.join(base, e, ".git"))]


def _all_checkouts():
    out = []
    for repo in _main_repos():
        out.append(repo)
        out.extend(_worktrees(repo))
    if os.path.isdir(PROJECTS):
        out.append(os.path.realpath(PROJECTS))
    return out


def _label(checkout):
    real = os.path.realpath(PROJECTS)
    if checkout == real:
        return "Projects"
    rel = os.path.relpath(checkout, real).split(os.sep)
    return rel[0] if len(rel) == 1 else "%s/%s" % (rel[0], rel[-1])


def _exclude(repo, rel):
    """Keep a generated file out of the repo's git status without touching its .gitignore.
    Only a main checkout has .git/info; worktrees share it and the hub has no git."""
    import subprocess
    if not os.path.isdir(os.path.join(repo, ".git")):
        return
    tracked = subprocess.run(["git", "-C", repo, "ls-files", "--error-unmatch", rel], capture_output=True).returncode == 0
    ignored = subprocess.run(["git", "-C", repo, "check-ignore", "-q", rel], capture_output=True).returncode == 0
    if tracked or ignored:
        return
    path = os.path.join(repo, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as handle:
        handle.write("/%s\n" % rel)


def _write_if_changed(path, text):
    old = open(path).read() if os.path.exists(path) else None
    if old == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    return True


def _read_json(path, jsonc=False):
    """The parsed file, {} when missing, None when unparsable."""
    if not os.path.exists(path):
        return {}
    try:
        text = open(path).read()
        if jsonc:
            text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
        data = json.loads(text)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _enable_in(checkout, name, server):
    """Switch `name` on in one checkout for pi (.pi/mcp.json), Codex (.codex/config.toml),
    opencode (.opencode/opencode.jsonc) and Antigravity (.agents/mcp_config.json): pi, Codex and
    opencode override just `enabled` over the user-level entry, while Antigravity gets the full
    server entry (its global file omits project servers to avoid name collisions). Returns the
    files that changed."""
    changed = []
    rel = ".pi/mcp.json"
    path = os.path.join(checkout, rel)
    data = json.load(open(path)) if os.path.exists(path) else {}
    entry = data.setdefault("mcpServers", {}).setdefault(name, {})
    # A repo that defines the server itself (a url or command) is not ours to edit.
    if not (entry.get("url") or entry.get("command")):
        entry["enabled"] = True
        if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
            changed.append(rel)
    # Codex: project config layers merge table by table.
    rel = ".codex/config.toml"
    path = os.path.join(checkout, rel)
    text = open(path).read() if os.path.exists(path) else ""
    if _write_if_changed(path, _set_toml_key(text, "mcp_servers.%s" % name, "enabled", "true")):
        changed.append(rel)
    # opencode: .opencode/ config merges over the global one, key by key.
    rel = ".opencode/opencode.jsonc"
    path = os.path.join(checkout, rel)
    data = json.loads(re.sub(r"^\s*//.*$", "", open(path).read(), flags=re.M)) if os.path.exists(path) else {}
    data.setdefault("mcp", {}).setdefault(name, {})["enabled"] = True
    if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
        changed.append(rel)
    rel = ".agents/mcp_config.json"
    path = os.path.join(checkout, rel)
    data = json.load(open(path)) if os.path.exists(path) else {}
    have = (data.get("mcpServers") or {}).get(name)
    if have is None or _agy_spec(have) != _agy_spec(server):
        data.setdefault("mcpServers", {})[name] = _agy_entry(server)
        if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
            changed.append(rel)
    return changed


def _drop_toml_table(text, table):
    """Remove [table] when it holds nothing but `enabled = true` (what _enable_in wrote)."""
    blocks, current = [], (None, [])
    for line in text.splitlines():
        match = _HEADER.match(line)
        if match and not line.lstrip().startswith("#"):
            blocks.append(current)
            current = (match.group(1).strip(), [line])
        else:
            current[1].append(line)
    blocks.append(current)
    out = []
    for name, body in blocks:
        if name == table:
            lines = [l.strip() for l in body[1:] if l.strip() and not l.strip().startswith("#")]
            if lines == ["enabled = true"]:
                continue
        out.extend(body)
    if len(out) == len(text.splitlines()):
        return text
    result = "\n".join(out).strip("\n")
    return result + "\n" if result else ""


def _disable_in(checkout, name, server):
    """Undo _enable_in for the entries it wrote (and only those). Returns the files changed."""
    changed = []
    rel = ".pi/mcp.json"
    path = os.path.join(checkout, rel)
    data = _read_json(path)
    if data and (data.get("mcpServers") or {}).get(name) == {"enabled": True}:
        del data["mcpServers"][name]
        if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
            changed.append(rel)
    rel = ".codex/config.toml"
    path = os.path.join(checkout, rel)
    if os.path.exists(path):
        text = open(path).read()
        if _write_if_changed(path, _drop_toml_table(text, "mcp_servers.%s" % name)):
            changed.append(rel)
    rel = ".opencode/opencode.jsonc"
    path = os.path.join(checkout, rel)
    data = _read_json(path, jsonc=True)
    if data and (data.get("mcp") or {}).get(name) == {"enabled": True}:
        del data["mcp"][name]
        if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
            changed.append(rel)
    rel = ".agents/mcp_config.json"
    path = os.path.join(checkout, rel)
    data = _read_json(path)
    have = (data or {}).get("mcpServers", {}).get(name)
    if have is not None and _agy_spec(have) == _agy_spec(server):
        del data["mcpServers"][name]
        if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
            changed.append(rel)
    return changed


def _worktreeinclude(repo):
    """PiFi copies the git-ignored files that a repo's .worktreeinclude names into each new
    worktree: list the harness project files there, unless the repo tracks its own list."""
    import subprocess
    if not os.path.isdir(os.path.join(repo, ".git")):
        return False
    rel = ".worktreeinclude"
    if subprocess.run(["git", "-C", repo, "ls-files", "--error-unmatch", rel], capture_output=True).returncode == 0:
        return False
    path = os.path.join(repo, rel)
    text = open(path).read() if os.path.exists(path) else ""
    have = set(text.splitlines())
    missing = ["/" + f for f in PROJECT_FILES if "/" + f not in have]
    if not missing:
        return False
    if text and not text.endswith("\n"):
        text += "\n"
    _write_if_changed(path, text + "\n".join(missing) + "\n")
    _exclude(repo, rel)
    return True


def enable_project_servers():
    """Switch each scoped server on in its checkouts (matching repositories, their existing
    .worktrees/* checkouts and the hub) and off again in every other checkout that still has
    the override we wrote. Claude Code gets the full server at local scope from
    modify_private_dot_claude.json instead. Generated files that git would otherwise show go
    into the repo's .git/info/exclude. Prints what changed."""
    all_servers = mcp_servers()
    for name, repos in project_servers().items():
        server = all_servers[name]
        targets = set()
        for repo in repos:
            for checkout in [repo] + _worktrees(repo):
                targets.add(checkout)
                changed = _enable_in(checkout, name, server)
                for rel in changed:
                    _exclude(repo, rel)
                if changed:
                    print("%s: %s on in %s" % (_label(checkout), name, ", ".join(changed)))
            _worktreeinclude(repo)
        for checkout in _all_checkouts():
            if checkout in targets:
                continue
            changed = _disable_in(checkout, name, server)
            if changed:
                print("%s: %s off in %s" % (_label(checkout), name, ", ".join(changed)))


# Repo-owned servers: a repository (or Claude Code's local scope for it) may define servers for
# one harness only: .mcp.json reaches Claude Code, .pi/mcp.json pi. mirror_project_servers()
# copies Claude Code's into .pi/mcp.json (tagged MIRROR_TAG, so they are updated and removed
# with their source) and pi_servers_for_claude() feeds pi's into Claude Code's local scope, so
# the two harnesses see the same servers in every checkout. A tracked .pi/mcp.json is the
# repo's to change: it is never written here.
MIRROR_TAG = "mirroredFrom"
_PI_KEYS = ("command", "args", "env", "cwd", "url", "headers")


def _defines(entry):
    return isinstance(entry, dict) and bool(entry.get("url") or entry.get("command"))


def _pi_from_claude(entry):
    out = {k: entry[k] for k in _PI_KEYS if entry.get(k) not in (None, {}, [])}
    oauth = {k: v for k, v in (entry.get("oauth") or {}).items() if k in ("clientId", "callbackPort")}
    if oauth:
        out["oauth"] = oauth
    out[MIRROR_TAG] = "claude"
    return out


def _claude_from_pi(entry):
    """Claude Code's form of a pi server, or None when it has no equivalent (a provider `auth`,
    or a cwd other than the project root, which Claude Code cannot set)."""
    if entry.get("auth") or entry.get("cwd") not in (None, ".", "./"):
        return None
    if entry.get("url"):
        out = {"type": "http", "url": entry["url"]}
        if entry.get("headers"):
            out["headers"] = dict(entry["headers"])
        oauth = entry.get("oauth") or {}
        if oauth.get("clientId"):
            port = oauth.get("callbackPort")
            # Our Authelia clients: pi listens on 127.0.0.1:8765, Claude Code on localhost:8766.
            out["oauth"] = {"clientId": oauth["clientId"],
                            "callbackPort": CALLBACK_PORT["claude"] if port in (None, 8765) else port}
        return out
    out = {"type": "stdio", "command": entry["command"], "args": list(entry.get("args") or [])}
    if entry.get("env"):
        out["env"] = dict(entry["env"])
    return out


def _tracked(repo, rel):
    import subprocess
    return subprocess.run(["git", "-C", repo, "ls-files", "--error-unmatch", rel],
                          capture_output=True).returncode == 0


def _claude_live():
    path = os.path.join(HOME, ".claude.json")
    return _read_json(path) or {}


def pi_servers_for_claude():
    """{repo: {name: Claude entry}}: the servers each main checkout's .pi/mcp.json defines itself
    (not mirrored there from Claude Code) that its .mcp.json does not, minus the shared set's
    names (those reach Claude Code from mcp.managed.json)."""
    managed = set(mcp_servers())
    out = {}
    for repo in _main_repos():
        pi = (_read_json(os.path.join(repo, ".pi/mcp.json")) or {}).get("mcpServers") or {}
        cc = (_read_json(os.path.join(repo, ".mcp.json")) or {}).get("mcpServers") or {}
        want = {}
        for name, entry in pi.items():
            if not _defines(entry) or entry.get(MIRROR_TAG) or name in cc or name in managed:
                continue
            converted = _claude_from_pi(entry)
            if converted:
                want[name] = converted
        if want:
            out[repo] = want
    return out


def mirror_project_servers(claude=None):
    """Copy the servers Claude Code sees in each checkout and pi does not (its .mcp.json, and
    its local scope in ~/.claude.json minus shared and pi-mirrored ones) into the checkout's
    .pi/mcp.json, and drop mirrored copies whose source is gone. Prints what changed."""
    claude = _claude_live() if claude is None else claude
    managed = set(mcp_servers())
    from_pi = pi_servers_for_claude()
    for repo in _main_repos():
        for checkout in [repo] + _worktrees(repo):
            rel = ".pi/mcp.json"
            if _tracked(checkout, rel):
                continue
            path = os.path.join(checkout, rel)
            data = _read_json(path)
            if data is None:
                continue
            have = data.get("mcpServers") or {}
            source = dict(((claude.get("projects") or {}).get(checkout) or {}).get("mcpServers") or {})
            for name in list(source):
                if name in managed or name in from_pi.get(checkout, {}):
                    source.pop(name)
            source.update((_read_json(os.path.join(checkout, ".mcp.json")) or {}).get("mcpServers") or {})
            want = {n: _pi_from_claude(e) for n, e in source.items()
                    if _defines(e) and (n not in have or (have[n] or {}).get(MIRROR_TAG))}
            servers = {n: e for n, e in have.items() if not (e or {}).get(MIRROR_TAG) or n in want}
            servers.update(want)
            if servers == have:
                continue
            data["mcpServers"] = servers
            if not servers and set(data) == {"mcpServers"} and not os.path.exists(path):
                continue
            if _write_if_changed(path, json.dumps(data, indent=2) + "\n"):
                _exclude(repo, rel)
                added = sorted(set(servers) - set(have))
                gone = sorted(set(have) - set(servers))
                print("%s: pi mirrors %s" % (_label(checkout), ", ".join(
                    ["+" + n for n in added] + ["-" + n for n in gone]) or "updated"))


# Fixed OAuth callback ports for pre-registered clients (mcp.json oauth.clientId): Claude Code
# redirects to `localhost`, which Authelia matches exactly; Codex listens on 127.0.0.1.
CALLBACK_PORT = {"claude": 8766, "codex": 8767}
# Codex needs two more keys for those clients. Its default redirect is /callback/<random>, which
# Authelia rejects (the path must be /callback), and it requests every scope the authorization
# server lists (email, groups, ...), where Authelia's mcp clients allow only these three.
CODEX_CALLBACK_URL = "http://127.0.0.1:%d/callback" % CALLBACK_PORT["codex"]
CODEX_SCOPES = ["openid", "profile", "offline_access"]


def _client_id(server):
    return (server.get("oauth") or {}).get("clientId") or (server.get("oauth") or {}).get("client_id")


def _spec(server):
    if "url" in server:
        spec = {"url": server["url"]}
        if _client_id(server):
            spec["clientId"] = _client_id(server)
        return spec
    return {"command": server.get("command"), "args": list(server.get("args", [])), "env": dict(server.get("env", {}))}


def _claude_entry(server):
    if "url" in server:
        entry = {"type": "http", "url": server["url"]}
        if _client_id(server):
            entry["oauth"] = {"clientId": _client_id(server), "callbackPort": CALLBACK_PORT["claude"]}
        return entry
    return dict({"type": "stdio"}, **_spec(server))


def _agy_spec(entry):
    url = entry.get("serverUrl") or entry.get("url")
    if url:
        spec = {"serverUrl": url}
        if _client_id(entry):
            spec["clientId"] = _client_id(entry)
        return spec
    return {"command": entry.get("command"), "args": list(entry.get("args", [])), "env": dict(entry.get("env", {}))}


def _agy_entry(server):
    if "url" in server:
        entry = {"serverUrl": server["url"]}
        if _client_id(server):
            entry["oauth"] = {"clientId": _client_id(server)}
        return entry
    entry = {"command": server.get("command"), "args": list(server.get("args", []))}
    if server.get("env"):
        entry["env"] = dict(server["env"])
    return entry


def merge_agy_mcp(live, servers):
    """~/.gemini/config/mcp_config.json: each enabled shared server set globally; entries whose
    effective transport/endpoint/clientId already match are left verbatim so user tweaks
    (disabled, timeoutSeconds, tools, headers) survive. Disabled, wrong-host, and project-scoped
    servers are omitted globally (project servers go into <repo>/.agents/mcp_config.json)."""
    current = {k: v for k, v in live.get("mcpServers", {}).items() if k not in RETIRED_MCP or k in servers}
    for name, server in servers.items():
        if server.get("enabled") is False:
            current.pop(name, None)
            continue
        if name in current and isinstance(current[name], dict) and _agy_spec(current[name]) == _agy_spec(server):
            continue
        current[name] = _agy_entry(server)
    return live if current == live.get("mcpServers", {}) else dict(live, mcpServers=current)


# What Claude Code writes for a project it has not opened yet (`claude mcp add -s local`).
_CLAUDE_PROJECT = {"allowedTools": [], "mcpContextUris": [], "mcpServers": {}, "enabledMcpjsonServers": [],
                   "disabledMcpjsonServers": [], "hasTrustDialogAccepted": False}


def merge_claude_mcp(live, servers, projects=None, mirrored=None):
    """~/.claude.json: each shared server set at user scope; an entry that already says the
    same thing is left exactly as Claude wrote it. Claude's own servers are untouched. A server
    with "enabled": false is removed from user scope instead, and `projects` ({name: [repo]})
    puts it at local scope in each of its repositories and takes it out of any other repository
    whose local entry is that same server."""
    current = {k: v for k, v in live.get("mcpServers", {}).items() if k not in RETIRED_MCP or k in servers}
    for name, server in servers.items():
        if server.get("enabled") is False:
            current.pop(name, None)
            continue
        if name in current and _spec(current[name]) == _spec(server):
            continue
        current[name] = _claude_entry(server)
    merged = live if current == live.get("mcpServers", {}) else dict(live, mcpServers=current)
    # Retired servers leave Claude's project scopes too, not just user scope.
    for repo, entry in (live.get("projects") or {}).items():
        stale = [k for k in (entry or {}).get("mcpServers") or {} if k in RETIRED_MCP and k not in servers]
        if stale:
            kept = {k: v for k, v in entry["mcpServers"].items() if k not in stale}
            merged = dict(merged, projects=dict(merged.get("projects") or {}, **{repo: dict(entry, mcpServers=kept)}))
    for name, repos in (projects or {}).items():
        for repo in repos:
            entry = (merged.get("projects") or {}).get(repo) or json.loads(json.dumps(_CLAUDE_PROJECT))
            have = (entry.get("mcpServers") or {}).get(name)
            if have is not None and _spec(have) == _spec(servers[name]):
                continue
            entry = dict(entry, mcpServers=dict(entry.get("mcpServers") or {}, **{name: _claude_entry(servers[name])}))
            merged = dict(merged, projects=dict(merged.get("projects") or {}, **{repo: entry}))
    for name, repos in (projects or {}).items():
        for repo, entry in list((merged.get("projects") or {}).items()):
            have = (entry.get("mcpServers") or {}).get(name)
            if repo in repos or have is None or _spec(have) != _spec(servers[name]):
                continue
            entry = dict(entry, mcpServers={k: v for k, v in entry["mcpServers"].items() if k != name})
            merged = dict(merged, projects=dict(merged["projects"], **{repo: entry}))
    # `mirrored` ({repo: {name: entry}}, pi_servers_for_claude): servers a repo defines for pi only.
    for repo, want in (mirrored or {}).items():
        for name, server in want.items():
            entry = (merged.get("projects") or {}).get(repo) or json.loads(json.dumps(_CLAUDE_PROJECT))
            have = (entry.get("mcpServers") or {}).get(name)
            if have is not None and _spec(have) == _spec(server) and have.get("headers") == server.get("headers"):
                continue
            entry = dict(entry, mcpServers=dict(entry.get("mcpServers") or {}, **{name: server}))
            merged = dict(merged, projects=dict(merged.get("projects") or {}, **{repo: entry}))
    return merged


# ---- ~/.codex/config.toml -----------------------------------------------------

_HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")

# Keys pinned inside tables Codex owns: (table pattern, key, TOML value, table to create when
# no table matches, or None to pin only where Codex already wrote the table).
CODEX_PINS = (
    # Codex desktop's "import from other agents" sync copied Cursor's built-in skills into
    # ~/.agents/skills (renaming Cursor to Codex in them), wrote a stale ~/AGENTS.md, and
    # enabled every Claude Cowork plugin. Skills and instructions come from this repo instead.
    (re.compile(r"desktop$"), "external-agent-import-sync-enabled", "false", None),
    # The Cowork plugins that sync enabled: ~120 business skills (legal, HR, sales, ...).
    (re.compile(r'plugins\."[^"]+@claude-cowork"$'), "enabled", "false", None),
    # Codex-managed worktrees always go to $CODEX_HOME/worktrees, detached, and nothing can
    # redirect them; checkouts belong in <project>/.worktrees (docs/agents.md).
    (re.compile(r"features$"), "worktrees", "false", "features"),
    # ~/.codex/hooks.json (herdr's state hooks) runs only with hooks on.
    (re.compile(r"features$"), "hooks", "true", "features"),
    # Codex's shared background server keeps the first terminal's environment, so herdr would
    # attribute every Codex session to that first pane.
    (re.compile(r"features$"), "daemon_auto_start", "false", "features"),
    # Codex's default status line plus the branch, the most of the shared git status
    # (~/.local/bin/git-status-line) Codex can show: it has no dirty or ahead/behind item.
    (re.compile(r"tui$"), "status_line",
     '["model-with-reasoning", "current-dir", "git-branch", "thread-name"]', "tui"),
    # Modal Vim editing in the Codex prompt composer (matching Claude Code, pi and agy).
    (re.compile(r"tui$"), "vim_mode_default", "true", "tui"),
    # Keep the welcome screen clean (matching agy showTips = false).
    (re.compile(r"tui$"), "show_tooltips", "false", "tui"),
)


def _pin(table, body):
    for pattern, key, value, _ in CODEX_PINS:
        if not pattern.match(table or ""):
            continue
        line = "%s = %s" % (key, value)
        key_re = re.compile(r"^\s*%s\s*=" % re.escape(key))
        hits = [i for i, l in enumerate(body) if key_re.match(l)]
        if hits:
            if body[hits[0]].strip() != line:
                body[hits[0]] = line
        else:
            body.insert(1, line)
    return body


def _set_toml_key(text, table, key, value):
    """Set `key = value` in [table], adding the table at the end if it is missing."""
    blocks, current = [], (None, [])
    for line in text.splitlines():
        match = _HEADER.match(line)
        if match and not line.lstrip().startswith("#"):
            blocks.append(current)
            current = (match.group(1).strip(), [line])
        else:
            current[1].append(line)
    blocks.append(current)
    line = "%s = %s" % (key, value)
    key_re = re.compile(r"^\s*%s\s*=" % re.escape(key))
    out, found = [], False
    for name, body in blocks:
        if name == table:
            found = True
            hits = [i for i, l in enumerate(body) if key_re.match(l)]
            if hits:
                body[hits[0]] = line
            else:
                body.insert(1, line)
        out.extend(body)
    if not found:
        if out and out[-1].strip():
            out.append("")
        out.extend(["[%s]" % table, line])
    return "\n".join(out).strip("\n") + "\n"


def trust_codex_projects(text, repos):
    """Codex reads a repo's .codex/config.toml only for a trusted project, and trusting a
    parent directory does not cover it. Trust each repo that a project server is enabled in,
    unless the config already says something about it."""
    for repo in repos:
        table = 'projects.%s' % json.dumps(repo)
        if not any((m := _HEADER.match(l)) and m.group(1).strip() == table for l in text.splitlines()):
            text = _set_toml_key(text, table, "trust_level", '"trusted"')
    return text


def _toml_table(name, server):
    q = json.dumps  # a JSON string is a valid TOML basic string
    spec = _spec(server)
    lines = ["[mcp_servers.%s]" % name]
    if server.get("enabled") is False:
        lines.append("enabled = false")
    if "url" in spec:
        lines.append("url = %s" % q(spec["url"]))
        if "clientId" in spec:
            lines.append("scopes = [%s]" % ", ".join(q(s) for s in CODEX_SCOPES))
            lines += ["", "[mcp_servers.%s.oauth]" % name,
                      "client_id = %s" % q(spec["clientId"]), "callback_port = %d" % CALLBACK_PORT["codex"],
                      "callback_url = %s" % q(CODEX_CALLBACK_URL)]
    else:
        lines.append("command = %s" % q(spec["command"]))
        lines.append("args = [%s]" % ", ".join(q(a) for a in spec["args"]))
        if spec["env"]:
            lines += ["", "[mcp_servers.%s.env]" % name]
            lines += ["%s = %s" % (k, q(v)) for k, v in spec["env"].items()]
    return lines


def merge_codex_toml(text, servers):
    """Replace or append one [mcp_servers.<name>] table (and its subtables) per shared server,
    and apply CODEX_PINS. Text-level, so comments, ordering and every other table are kept as
    Codex wrote them."""
    lines = text.splitlines()
    # Split into blocks: (table name or None for the preamble, lines).
    blocks, current = [], (None, [])
    for line in lines:
        match = _HEADER.match(line)
        if match and not line.lstrip().startswith("#"):
            blocks.append(current)
            current = (match.group(1).strip(), [line])
        else:
            current[1].append(line)
    blocks.append(current)
    # A table may appear once in TOML; fold repeats (an earlier version of the pins below
    # wrote `[features]` once per key) into the first, dropping the repeated header.
    merged, first = [], {}
    for table, body in blocks:
        if table is not None and table in first:
            target = merged[first[table]][1]
            while target and not target[-1].strip():
                target.pop()
            target.extend(l for l in body[1:] if l.strip())
            target.append("")
            continue
        if table is not None:
            first[table] = len(merged)
        merged.append((table, list(body)))
    blocks = merged

    retired = [n for n in RETIRED_MCP if n not in servers]
    blocks = [(t, b) for t, b in blocks
              if not any(t == "mcp_servers.%s" % n or (t or "").startswith("mcp_servers.%s." % n) for n in retired)]

    def owner(table):
        for name in servers:
            if table == "mcp_servers.%s" % name or (table or "").startswith("mcp_servers.%s." % name):
                return name
        return None

    out, done = [], set()
    for table, body in blocks:
        name = owner(table)
        if name is None:
            out.extend(_pin(table, list(body)))
            continue
        if name in done:
            continue
        done.add(name)
        old = [l for t, b in blocks if owner(t) == name for l in b]
        new = _toml_table(name, servers[name])
        if [l for l in old if l.strip()] == new:
            out.extend(old)
        else:
            trailing = len(old) - len("\n".join(old).rstrip().split("\n"))
            out.extend(new + [""] * max(trailing, 1))
    for name, server in servers.items():
        if name not in done:
            if out and out[-1].strip():
                out.append("")
            out.extend(_toml_table(name, server))
    tables = [t for t, _ in blocks]
    # Pins whose table is missing: one new table each, holding all of that table's pins.
    # (One per pin wrote `[features]` three times on a fresh file, which Codex rejects as
    # a duplicate key.)
    missing = {}
    for pattern, key, value, create in CODEX_PINS:
        if create and not any(pattern.match(t or "") for t in tables):
            missing.setdefault(create, []).append("%s = %s" % (key, value))
    for create, lines in missing.items():
        if out and out[-1].strip():
            out.append("")
        out.extend(["[%s]" % create] + lines)
    result = "\n".join(out)
    if text.endswith("\n") or not text:
        result = result.rstrip("\n") + "\n"
    return result
