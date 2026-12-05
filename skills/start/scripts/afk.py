#!/usr/bin/env python3
"""
afk.py: part of afk-build. Standard library only (Python 3.8+).

  python3 afk.py status [--guide]   what this project needs next, and the one command for it
                                   (--guide adds the instructions and template for that step)
  python3 afk.py scaffold           create CLAUDE.md, PROGRESS.md, subagents, settings, runner and launcher
  python3 afk.py show <template>    print a template, for example CLAUDE.md or agents/tester.md

Both work from the project root, or from a repo inside a workspace folder.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "templates"
sys.path.insert(0, str(HERE))
from autorun import ROLES, ensure_excluded, spec_sections  # noqa: E402

AGENTS = ROLES + ("explore",)
SCAFFOLD = ["CLAUDE.md", "PROGRESS.md", "afk", "autorun/autorun.py", "autorun/settings.json"] \
    + [f".claude/agents/{a}.md" for a in AGENTS]
DRAFT_RE = re.compile(r"Status:\**\s*DRAFT", re.I)
# The plugin skill folder is named "start" (/afk-build:start); a copied skill is named after its folder.
SKILL_CMD = "/afk-build:start" if HERE.parent.name == "start" else "/" + HERE.parent.name


def find_root(cwd: Path) -> Path:
    if (cwd / "SPEC.md").exists():
        return cwd
    if (cwd / ".git").exists() and (cwd.parent / "SPEC.md").exists():
        return cwd.parent
    return cwd


def repos(root: Path) -> list:
    if (root / ".git").exists():
        return ["."]
    return sorted(d.name for d in root.iterdir() if d.is_dir() and (d / ".git").exists())


def has_commit(repo: Path) -> bool:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", "HEAD"],
                          capture_output=True).returncode == 0


def pid_alive(lock: Path) -> bool:
    try:
        os.kill(int(lock.read_text().strip()), 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


# ------------------------------------------------------------------ status

def status(cwd: Path):
    """Returns (step, why, next_lines, extra_lines)."""
    root = find_root(cwd)
    rel = os.path.relpath(root / "afk", cwd)
    afk = rel if "/" in rel else "./" + rel
    spec = root / "SPEC.md"
    if not spec.exists():
        return "interview", "There is no SPEC.md here yet.", \
            [f"Run {SKILL_CMD} and answer the interview questions; Claude writes SPEC.md."], []
    if DRAFT_RE.search(spec.read_text()):
        return "interview", "SPEC.md is still a draft (Status: DRAFT).", \
            [f"Run {SKILL_CMD} to continue the interview."], []
    missing = [p for p in SCAFFOLD if not (root / p).exists()]
    if missing:
        return "scaffold", "The spec is complete, but these project files are missing: " + ", ".join(missing), \
            [f"Run {SKILL_CMD}: it creates the project files."], []
    plan_path = root / "plan.json"
    if not plan_path.exists():
        return "plan", "The project is set up, but no milestone is planned (no plan.json).", \
            [f"Run {SKILL_CMD}: it plans the next milestone in plan mode, and you approve the plan."], []
    try:
        plan = json.loads(plan_path.read_text())
        m = plan["milestone"]
        slices = plan["slices"]
    except (ValueError, KeyError, TypeError) as e:
        return "plan", f"plan.json cannot be read ({e}).", [f"Run {SKILL_CMD}: it fixes the plan."], []
    auto = root / "autorun"
    if (auto / "LOCK").exists() and pid_alive(auto / "LOCK"):
        log = (auto / "runner.log").read_text().splitlines()[-5:] if (auto / "runner.log").exists() else []
        return "running", f"The runner is working on milestone {m} right now.", \
            ["Wait for it; it notifies you when it needs you. To stop it after the current step: touch autorun/STOP"], \
            ["Last log lines:"] + log
    state_path = auto / f"state-{m}.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else None
    if state and state.get("complete"):
        return "plan", f"Milestone {m} is complete and its gate passed.", \
            [f"Review and merge the branch autorun/{m} yourself (git log autorun/{m}), "
             f"then run {SKILL_CMD} to plan the next milestone."], []
    check = subprocess.run([sys.executable, str(auto / "autorun.py"), "--workspace", str(root), "--check"],
                           capture_output=True, text=True)
    if check.returncode != 0:
        errs = [l for l in (check.stdout + check.stderr).splitlines() if l.strip()]
        return "plan", "plan.json does not pass the runner's check.", \
            [f"Run {SKILL_CMD}: it fixes plan.json until `{afk} --check` prints OK."], errs[-20:]
    if state is None:
        first = next((s["id"] for s in slices if s.get("kind", "build") == "build" and not s.get("depends_on")),
                     slices[0]["id"])
        return "ready", f"Milestone {m} is planned and checked ({len(slices)} slices).", \
            [f"Watch the first slice run (supervised): {afk} --only {first}",
             f"Then the overnight run: {afk}"], []
    st = state.get("slices", {})
    by = {s["id"]: s for s in slices}

    def status_of(sid):
        return st.get(sid, {}).get("status", "pending")

    blocked = [sid for sid in by if status_of(sid) == "blocked"]
    failed = [sid for sid in by if status_of(sid) == "failed"]
    waiting = [(sid, w) for sid, s in by.items() if status_of(sid) == "pending"
               and all(status_of(d) == "done" for d in s.get("depends_on", []))
               for w in s.get("wait_for", []) if not (root / w).exists()]
    if blocked or waiting:
        nxt, extra = [], []
        for sid in blocked:
            nxt.append(f"Answer {sid}: write your answer as plain text in autorun/answers/{sid}.md")
        for sid, w in waiting:
            nxt.append(f"Sign off {sid}: check its notes in plan.json, then create {w} (any text)")
        nxt.append(f"Then continue: {afk}")
        inbox = auto / "INBOX.md"
        if blocked and inbox.exists():
            extra = ["autorun/INBOX.md:"] + inbox.read_text().splitlines()
        return "needs-you", "The run is waiting for you: " + ", ".join(blocked + [w[0] for w in waiting]), nxt, extra
    if failed:
        return "failed", "These slices failed after their fix rounds: " + ", ".join(failed), \
            [f"Read autorun/REPORT.md and autorun/logs/<slice>/, then retry: {afk} --retry {' '.join(failed)}"], []
    done = sum(1 for sid in by if status_of(sid) == "done")
    if done == len(by):
        return "gate", f"Every slice of {m} is done, but the milestone gate has not passed.", \
            [f"Read autorun/REPORT.md, fix the failing command on the branch autorun/{m} and commit, then run: {afk}"], []
    return "ready", f"Milestone {m} is in progress: {done} of {len(by)} slices done.", [f"Continue: {afk}"], []


GUIDES = {"interview": ("interview.md", "SPEC.md"), "scaffold": ("scaffold.md", None),
          "plan": ("plan.md", "plan.json")}


def print_guide(step: str):
    """The skill reads its instructions through this script, so no file outside the project needs a Read."""
    guide, template = GUIDES.get(step, ("run.md", None))
    text = (HERE.parent / "steps" / guide).read_text().replace("<skill folder>", str(HERE.parent))
    print(f"\n=== GUIDE for this step (steps/{guide}) ===\n{text}")
    if template:
        print(f"=== TEMPLATE templates/{template} ===\n{(TEMPLATES / template).read_text()}")


def show(name: str) -> int:
    path = (TEMPLATES / name).resolve()
    if TEMPLATES.resolve() not in path.parents or not path.is_file():
        print(f"No template named {name}. Templates: " + ", ".join(
            str(p.relative_to(TEMPLATES)) for p in sorted(TEMPLATES.rglob("*")) if p.is_file()))
        return 1
    print(path.read_text())
    return 0


def print_status(cwd: Path, guide=False):
    root = find_root(cwd)
    rs = repos(root)
    layout = "single repo" if rs == ["."] else "workspace (repos: " + (", ".join(rs) or "none yet") + ")"
    step, why, nxt, extra = status(cwd)
    print(f"ROOT: {root}\nLAYOUT: {layout}\nSTEP: {step}\nWHY: {why}")
    for i, line in enumerate(nxt):
        print(("NEXT: " if i == 0 else "THEN: ") + line)
    for line in extra:
        print("  " + line)
    if guide:
        print_guide(step)
    return 0


# ---------------------------------------------------------------- scaffold

def section_body(sections: dict, tok: str) -> str:
    text = sections.get(tok)
    if not text:
        return f"(SPEC section {tok} is missing. Add it, then update this list.)"
    return "\n".join(text.splitlines()[1:]).strip() or f"(SPEC section {tok} is empty.)"


def dod_commands(section9: str) -> list:
    cmds, in_code = [], False
    for line in section9.splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        line = re.sub(r"\s{2,}#.*$", "", line).strip()
        if in_code and line and not line.startswith("#") and not line.endswith("\\"):
            cmds.append(line)
    return list(dict.fromkeys(cmds))


def layout_text(root: Path, rs: list) -> str:
    files = "`SPEC.md`, `PLAN.md`, `plan.json`, `PROGRESS.md`, this file, `.claude/agents/`, `afk` and `autorun/`"
    if rs == ["."]:
        return (f"Single repo: this folder is the git repository, and slices use `\"repo\": \".\"`. {files} are kept "
                "out of git through `.git/info/exclude` (local only).")
    rows = "\n".join(f"| `{r}` |" for r in rs)
    return (f"Workspace: this folder is not a git repo. It holds the repos below. {files} live here, outside every "
            "repo. Start Claude Code inside a repo and this file loads from the parent folder; the subagents in "
            "`.claude/agents/` are only found by sessions started in this folder (the runner passes them itself).\n\n"
            f"| Repo |\n|---|\n{rows}")


def scaffold(cwd: Path) -> int:
    root = find_root(cwd)
    spec = root / "SPEC.md"
    if not spec.exists() or DRAFT_RE.search(spec.read_text()):
        print("SPEC.md is missing or still a draft. Finish the interview first.")
        return 1
    rs = repos(root)
    if not rs:
        print("No git repository found. Create the repos listed in SPEC 3.4 (git init) and run this again.")
        return 1
    text = spec.read_text()
    sections = spec_sections(text)
    title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), root.name)
    name = re.split(r"\s*[:—-]\s*SPEC\b", title)[0].strip() or root.name
    created, kept = [], []

    def put(rel, content=None, src=None, executable=False):
        dest = root / rel
        if dest.exists():
            kept.append(rel)
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src:
            shutil.copyfile(src, dest)
        else:
            dest.write_text(content)
        if executable:
            dest.chmod(0o755)
        created.append(rel)

    claude_md = (TEMPLATES / "CLAUDE.md").read_text()
    for key, value in (("{{PROJECT}}", name), ("{{LAYOUT}}", layout_text(root, rs)),
                       ("{{COMMANDS}}", section_body(sections, "9")),
                       ("{{NEVER}}", section_body(sections, "3.6")),
                       ("{{STOP_ASK}}", section_body(sections, "3.7"))):
        claude_md = claude_md.replace(key, value)
    put("CLAUDE.md", claude_md)
    put("PROGRESS.md", src=TEMPLATES / "PROGRESS.md")
    for a in AGENTS:
        put(f".claude/agents/{a}.md", src=TEMPLATES / "agents" / f"{a}.md")
    put("autorun/autorun.py", src=HERE / "autorun.py")
    settings = json.loads((TEMPLATES / "settings.json").read_text())
    for c in dod_commands(sections.get("9", "")):
        settings["permissions"]["allow"] += [f"Bash({c})", f"Bash({c} *)"]
    put("autorun/settings.json", json.dumps(settings, indent=2) + "\n")
    put("afk", src=TEMPLATES / "afk", executable=True)
    for d in ("answers", "signoff"):
        (root / "autorun" / d).mkdir(parents=True, exist_ok=True)
    excluded = ensure_excluded(root) if rs == ["."] else []

    print(f"Project: {name} ({'single repo' if rs == ['.'] else 'workspace: ' + ', '.join(rs)})")
    for rel in created:
        print(f"created  {rel}")
    for rel in kept:
        print(f"kept     {rel} (already there; not overwritten)")
    if excluded:
        print("excluded from git (.git/info/exclude): " + " ".join(excluded))
    for r in rs:
        if not has_commit(root / r):
            print(f"WARNING: repo '{r}' has no commits yet. Make one: "
                  f"git -C {r} commit --allow-empty -m 'Initial commit'")
    print("NEXT: review CLAUDE.md and autorun/settings.json, then plan the first milestone.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="afk-build helper: next step, or project scaffold.")
    ap.add_argument("command", nargs="?", default="status", choices=["status", "scaffold", "show"])
    ap.add_argument("name", nargs="?", help="template name, for show")
    ap.add_argument("--guide", action="store_true", help="with status: print the instructions for the step")
    ap.add_argument("--dir", default=os.getcwd(), help="folder to inspect (default: current folder)")
    args = ap.parse_args()
    cwd = Path(args.dir).resolve()
    if args.command == "show":
        return show(args.name or "")
    return print_status(cwd, args.guide) if args.command == "status" else scaffold(cwd)


if __name__ == "__main__":
    sys.exit(main())
