"""Move Pi's per-project plugin settings out of repositories into ~/.pi/agent/projects.

The pi-plugins suite reads a project's settings from
`<agent dir>/projects/home/<main checkout path under ~>/` (see its "Project settings" guide) and no
longer from the repository's `.pi/`, `.agents/` or `tool-gate.local.json` files. This merges what an
immediate `~/Projects/*` checkout still carries into that directory, then removes the repository
copies that Git does not track. Tracked files are never touched: a repository that committed them
removes them in its own commit. Idempotent; a second run changes nothing.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

TOOL_GATE = "tool-gate.json"
RULES = "tool-gate-rules.md"
# Plugin settings files other than tool-gate, each read from the project directory.
OTHER = (
    "issues.json", "pi-ship.json", "copy.json", "pi-subagents.json", "next-prompt.json", "cache-guard.json",
    "auto-effort.json", "model-waterfall.json", "pi-pressure.json", "pi-trends.json", "pi-todo.json",
)
# Lists that merge as an ordered, de-duplicated union; every other value is replaced by the later file.
UNION = {("permissions", "allow"), ("permissions", "ask"), ("permissions", "deny"),
         ("directories", "read"), ("directories", "write"), ("directories", "private"), ("directories", "derived")}


def warn(message):
    print(f"warning: {message}", file=sys.stderr)


def real(path):
    try:
        return Path(os.path.realpath(path))
    except OSError:
        return Path(path)


def project_dir(agent_dir, home, repo):
    """The plugins' own key (project-config.ts `projectConfigDir`): the checkout's real path under the real home."""
    absolute = real(repo)
    try:
        rel = absolute.relative_to(real(home))
        return agent_dir / "projects" / "home" / rel
    except ValueError:
        return agent_dir / "projects" / "root" / str(absolute).lstrip("/")


def is_linked_worktree(repo):
    git = repo / ".git"
    if not git.is_file():
        return False
    try:
        return "/worktrees/" in git.read_text()
    except OSError:
        return False


def tracked(repo, rel):
    """Whether Git tracks `rel`; unknown counts as tracked, so nothing is ever deleted on a doubt."""
    if not (repo / ".git").exists():
        return False
    try:
        run = subprocess.run(["git", "-C", str(repo), "ls-files", "--error-unmatch", "--", rel],
                             capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return True
    if run.returncode == 0:
        return True
    return run.returncode != 1


def dedupe(items):
    out, seen = [], set()
    for item in items:
        key = json.dumps(item, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def merge(base, over, path=()):
    out = dict(base)
    for key, value in over.items():
        here = path + (key,)
        current = out.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            out[key] = merge(current, value, here)
        elif here in UNION and isinstance(value, list) and isinstance(current if current is not None else [], list):
            out[key] = dedupe((current or []) + value)
        else:
            out[key] = value
    return out


def load_object(path):
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("not a JSON object")
    return value


class Migration:
    def __init__(self, home, agent_dir, dry_run):
        self.home, self.agent_dir, self.dry_run = home, agent_dir, dry_run

    def say(self, verb, text):
        print(f"{'would ' if self.dry_run else ''}{verb}: {text}")

    def write(self, path, text):
        if self.dry_run:
            return
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(text)
        path.chmod(0o600)

    def remove(self, repo, rel, represented):
        """Delete an untracked repository copy once its content is in the project directory."""
        path = repo / rel
        if not represented or not path.exists():
            return
        if tracked(repo, rel):
            print(f"kept (tracked): {path}")
            return
        if not self.dry_run:
            path.unlink()
        self.say("remove", path)

    def tool_gate(self, repo, central_dir):
        sources = [rel for rel in (".agents/tool-gate.json", ".pi/tool-gate.json", ".pi/tool-gate.local.json") if (repo / rel).is_file()]
        central = central_dir / TOOL_GATE
        if not sources:
            return
        try:
            merged = {}
            for rel in sources:
                merged = merge(merged, load_object(repo / rel))
            existing = load_object(central) if central.is_file() else None
            if existing is not None:
                merged = merge(merged, existing)
        except (OSError, ValueError) as error:
            warn(f"skip {repo}: tool-gate policy: {error}")
            return
        persistence = merged.get("persistence")
        if isinstance(persistence, dict):
            persistence.pop("project", None)
            if not persistence:
                del merged["persistence"]
        if merged != existing and (merged or existing is not None):
            self.write(central, json.dumps(merged, indent=2) + "\n")
            self.say("migrate", f"{', '.join(str(repo / rel) for rel in sources)} -> {central}")
        for rel in sources:
            self.remove(repo, rel, True)

    def rules(self, repo, central_dir):
        sources = [rel for rel in (f".agents/{RULES}", f".pi/{RULES}") if (repo / rel).is_file()]
        central = central_dir / RULES
        if not sources:
            return
        try:
            text = central.read_text() if central.is_file() else ""
            parts = [text.rstrip("\n")] if text.strip() else []
            for rel in sources:
                body = (repo / rel).read_text().strip()
                if body and body not in text:
                    parts.append(body)
        except OSError as error:
            warn(f"skip {repo}: tool-gate rules: {error}")
            return
        merged = "\n\n".join(parts) + "\n" if parts else ""
        if merged != text and merged:
            self.write(central, merged)
            self.say("migrate", f"{', '.join(str(repo / rel) for rel in sources)} -> {central}")
        for rel in sources:
            self.remove(repo, rel, True)

    def other(self, repo, central_dir, name):
        sources = [rel for rel in (f".agents/{name}", f".pi/{name}") if (repo / rel).is_file()]
        if not sources:
            return
        central = central_dir / name
        try:
            values = {rel: load_object(repo / rel) for rel in sources}
            existing = load_object(central) if central.is_file() else None
        except (OSError, ValueError) as error:
            warn(f"skip {repo}: {name}: {error}")
            return
        if existing is None:
            distinct = dedupe(list(values.values()))
            if len(distinct) == 1:
                self.write(central, json.dumps(distinct[0], indent=2) + "\n")
                self.say("migrate", f"{', '.join(str(repo / rel) for rel in sources)} -> {central}")
                existing = distinct[0]
        for rel, value in values.items():
            if existing is not None and value == existing:
                self.remove(repo, rel, True)
            else:
                warn(f"conflict {repo / rel} vs {central}; left in place")

    def leftovers(self, repo):
        tasks = repo / ".pi" / "tasks"
        if tasks.is_dir() and not tracked(repo, ".pi/tasks"):
            if not self.dry_run:
                import shutil
                shutil.rmtree(tasks, ignore_errors=True)
            self.say("remove", tasks)
        for directory in (repo / ".pi", repo / ".agents"):
            if directory.is_dir() and not self.dry_run:
                try:
                    (directory / ".DS_Store").unlink(missing_ok=True)
                    directory.rmdir()
                    self.say("remove", directory)
                except OSError:
                    pass

    def run(self):
        projects = self.home / "Projects"
        if not projects.is_dir():
            return
        for repo in sorted(projects.iterdir()):
            if repo.name.startswith(".") or not repo.is_dir() or repo.is_symlink() or is_linked_worktree(repo):
                continue
            central_dir = project_dir(self.agent_dir, self.home, repo)
            try:
                self.tool_gate(repo, central_dir)
                self.rules(repo, central_dir)
                for name in OTHER:
                    self.other(repo, central_dir, name)
                self.leftovers(repo)
            except Exception as error:  # One repository must not stop the others or the apply.
                warn(f"skip {repo}: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--agent-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    home = args.home.absolute()
    agent_dir = args.agent_dir or Path(os.environ.get("PI_CODING_AGENT_DIR") or home / ".pi" / "agent")
    Migration(home, agent_dir.absolute(), args.dry_run).run()


if __name__ == "__main__":
    main()
