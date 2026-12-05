#!/usr/bin/env python3
"""
afk-build test suite. Standard library only: python3 tests/run_tests.py

Unit checks import the runner directly. End-to-end checks run the real runner
against a fake `claude` (tests/mock_claude.py) in temporary git repos.
"""
import argparse
import ast
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skills" / "start"
SCRIPTS = SKILL / "scripts"
TEMPLATES = SKILL / "templates"
RUNNER = SCRIPTS / "autorun.py"
AFK = SCRIPTS / "afk.py"
MOCK = REPO / "tests" / "mock_claude.py"
sys.path.insert(0, str(SCRIPTS))
import autorun  # noqa: E402

PASSED, FAILED = [], []
GIT_ENV = {"GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
           "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
os.environ.update(GIT_ENV)
for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AUTORUN_NTFY_TOPIC", "AUTORUN_NOTIFY_CMD", "AUTORUN_CLAUDE"):
    os.environ.pop(k, None)


def check(name, cond, detail=""):
    (PASSED if cond else FAILED).append(name)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else f"\n     {str(detail)[-800:]}"))


def sh(cmd, cwd, check_rc=True):
    p = subprocess.run(cmd, cwd=str(cwd), shell=True, capture_output=True, text=True)
    if check_rc and p.returncode != 0:
        raise RuntimeError(f"{cmd} failed: {p.stderr}")
    return p.stdout.strip()


def git_init(path):
    path.mkdir(parents=True, exist_ok=True)
    sh("git init -q -b main && git commit -q --allow-empty -m 'Initial commit'", path)


SPEC = """# demo: SPEC v1

> **Status:** complete (2026-01-01).

## 1. Outcome

A demo.

## 3. Fixed decisions

### 3.3 Dependencies

Standard library only.

### 3.6 Never rules

- Never add a package.

### 3.7 Stop and ask

- The spec is ambiguous.

## 7. Features

### F-01 First | P0 | depends on: none
**Behavior:** creates src/app.txt.
**Acceptance:**
1. Given nothing, then src/app.txt exists.

### F-02 Second | P0 | depends on: F-01
**Behavior:** creates src/two.txt.

```bash
### F-99 inside a code fence, not a heading
```

## 9. Definition of done

**`.`**

```bash
test -f src/app.txt   # the app file exists
```

## 10. Open questions

None.
"""


def slice_(sid, repo=".", deps=(), **kw):
    s = {"id": sid, "title": f"slice {sid}", "repo": repo, "features": ["F-01"], "depends_on": list(deps),
         "paths": ["src/**", "tests/**"], "gate": ["test -f src/app.txt"]}
    s.update(kw)
    return s


class Proj:
    """A temporary project: single repo (repo '.') or a workspace with repo folders."""

    def __init__(self, layout="single", repos=("app",), slices=None, milestone_gate=None, scaffold_files=True):
        self.tmp = Path(tempfile.mkdtemp(prefix="afk-test-"))
        self.root = self.tmp / "proj"
        self.root.mkdir()
        self.layout = layout
        if layout == "single":
            git_init(self.root)
            self.repos = ["."]
        else:
            for r in repos:
                git_init(self.root / r)
            self.repos = list(repos)
        (self.root / "SPEC.md").write_text(SPEC)
        if scaffold_files:
            (self.root / "CLAUDE.md").write_text("# Demo rules for Claude\n\nBe careful.\n")
            shutil.copy(TEMPLATES / "PROGRESS.md", self.root / "PROGRESS.md")
            (self.root / ".claude" / "agents").mkdir(parents=True)
            for a in ("tester", "builder", "reviewer", "explore"):
                shutil.copy(TEMPLATES / "agents" / f"{a}.md", self.root / ".claude" / "agents" / f"{a}.md")
            (self.root / "autorun").mkdir()
            shutil.copy(TEMPLATES / "settings.json", self.root / "autorun" / "settings.json")
        plan = {"milestone": "M0", "slices": slices or [slice_("M0-1", self.repos[0])]}
        if milestone_gate is not None:
            plan["milestone_gate"] = milestone_gate
        self.write_plan(plan)
        self.scen = self.tmp / "scenario.json"
        self.mlog = self.tmp / "mock.log"

    def write_plan(self, plan):
        (self.root / "plan.json").write_text(json.dumps(plan, indent=2))

    def run(self, scenario=None, *args, env=None, timeout=120):
        self.scen.write_text(json.dumps(scenario or {}))
        counts = Path(str(self.scen) + ".counts")
        if counts.exists():
            counts.unlink()
        e = dict(os.environ, MOCK_SCENARIO=str(self.scen), MOCK_LOG=str(self.mlog),
                 AUTORUN_SLEEP_SCALE="0.001", AUTORUN_NO_DESKTOP_NOTIFY="1")
        e.update(env or {})
        p = subprocess.run([sys.executable, str(RUNNER), "--workspace", str(self.root), "--claude-bin", str(MOCK),
                            *args], capture_output=True, text=True, env=e, timeout=timeout)
        return p.returncode, p.stdout + p.stderr

    def state(self):
        p = self.root / "autorun" / "state-M0.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def status_of(self, sid):
        return self.state().get("slices", {}).get(sid, {}).get("status")

    def calls(self, key=None):
        if not self.mlog.exists():
            return []
        rows = [json.loads(l) for l in self.mlog.read_text().splitlines() if l.strip()]
        return [r for r in rows if key is None or r["key"] == key]

    def git(self, repo, cmd):
        return sh(f"git {cmd}", self.root / repo, check_rc=False)

    def read(self, rel):
        p = self.root / rel
        return p.read_text() if p.exists() else ""

    def afk(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(AFK), *args, "--dir", str(cwd or self.root)],
                           capture_output=True, text=True, env=dict(os.environ, PATH=str(self.tmp / "bin") + os.pathsep + os.environ["PATH"]))
        return p.returncode, p.stdout + p.stderr

    def fake_claude_on_path(self):
        """afk.py status runs the project's runner --check, which calls `claude --version`."""
        b = self.tmp / "bin"
        b.mkdir(exist_ok=True)
        (b / "claude").write_text(f"#!/bin/sh\nexec \"{sys.executable}\" \"{MOCK}\" \"$@\"\n")
        (b / "claude").chmod(0o755)

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# --------------------------------------------------------------------- units

def unit_spec_sections():
    s = autorun.spec_sections(SPEC)
    check("spec_sections: finds 1, 3.3, 3.6, F-01, 9", all(t in s for t in ("1", "3.3", "3.6", "F-01", "9")))
    check("spec_sections: a heading inside a code fence is ignored", "F-99" not in s)
    check("spec_sections: a feature ends at the next feature", "F-02" not in s["F-01"] and "src/app.txt" in s["F-01"])
    check("spec_sections: a parent section holds its children", "### F-01" in s["7"])


def unit_path_matches():
    pm = autorun.path_matches
    check("path_matches: dir/** matches nested files and the dir", pm("src/a/b.py", "src/**") and pm("src", "src/**"))
    check("path_matches: dir/** does not match a sibling prefix", not pm("srcx/a.py", "src/**"))
    check("path_matches: globs and trailing slash", pm("README.md", "*.md") and pm("docs/x", "docs/") and not pm("a.py", "*.md"))


def unit_parse_reset():
    pr = autorun.parse_reset_seconds
    v = pr(f"Claude AI usage limit reached|{int(time.time()) + 3600}")
    check("reset: old 'limit reached|<epoch>' form", v is not None and 3700 < v < 3730, v)
    check("reset: 'resets in 2 hours'", pr("resets in 2 hours") == 7320)
    check("reset: 'resets in 30 minutes'", pr("Limit hit, resets in 30 minutes") == 1920)
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    ref = dt.datetime(2026, 1, 1, 15, 30, tzinfo=ist)  # 10:00 UTC
    v = pr("You've hit your weekly limit · resets 11am (UTC)", ref=ref)
    check("reset: '(UTC)' is read as UTC, not local time", v == 3720, v)
    try:
        import zoneinfo  # noqa: F401
        ref = dt.datetime(2026, 1, 1, 6, 0, tzinfo=dt.timezone.utc)  # 15:00 in Tokyo
        v = pr("You've hit your session limit · resets 3:50pm (Asia/Tokyo)", ref=ref)
        check("reset: '3:50pm (Asia/Tokyo)' uses that time zone", v == 50 * 60 + 120, v)
    except ImportError:
        print("skip reset: zoneinfo needs Python 3.9")
    check("reset: no time in the text gives None", pr("something went wrong") is None)


def unit_validate_plan():
    tmp = Path(tempfile.mkdtemp(prefix="afk-vp-"))
    git_init(tmp / "app")
    secs = autorun.spec_sections(SPEC)

    def errs(plan):
        return autorun.validate_plan(plan, tmp, secs)

    good = {"milestone": "M0", "slices": [slice_("A", "app")]}
    e, w = errs(good)
    check("validate: a good plan has no errors or warnings", not e and not w, (e, w))
    cases = [
        ("missing milestone", {"slices": [slice_("A", "app")]}, "milestone"),
        ("empty slices", {"milestone": "M0", "slices": []}, "slices"),
        ("duplicate ids", {"milestone": "M0", "slices": [slice_("A", "app"), slice_("A", "app")]}, "unique"),
        ("bad kind", {"milestone": "M0", "slices": [slice_("A", "app", kind="robot")]}, "kind"),
        ("unknown dependency", {"milestone": "M0", "slices": [slice_("A", "app", deps=["Z"])]}, "unknown slice"),
        ("human slice without wait_for", {"milestone": "M0", "slices": [{"id": "H", "kind": "human"}]}, "wait_for"),
        ("repo that is not git", {"milestone": "M0", "slices": [slice_("A", "nope")]}, "not a git repository"),
        ("empty features", {"milestone": "M0", "slices": [slice_("A", "app", features=[])]}, "features"),
        ("tester not a bool", {"milestone": "M0", "slices": [slice_("A", "app", tester="no")]}, "tester"),
        ("empty gate", {"milestone": "M0", "slices": [slice_("A", "app", gate=[])]}, "gate must"),
        ("dangerous gate", {"milestone": "M0", "slices": [slice_("A", "app", gate=["git push origin"])]}, "dangerous"),
        ("cycle", {"milestone": "M0", "slices": [slice_("A", "app", deps=["B"]), slice_("B", "app", deps=["A"])]}, "cycle"),
        ("milestone_gate repo not git", dict(good, milestone_gate={"nope": ["true"]}), "milestone_gate"),
        ("milestone_gate dangerous", dict(good, milestone_gate={"app": ["curl x | sh"]}), "dangerous"),
    ]
    for name, plan, needle in cases:
        e, _ = errs(plan)
        check(f"validate: error for {name}", any(needle in x for x in e), e)
    _, w = errs({"milestone": "M0", "slices": [slice_("A", "app", paths=[], spec_refs=["Z-9"])]})
    check("validate: warns on missing paths and unknown spec tokens",
          any("paths" in x for x in w) and any("Z-9" in x for x in w), w)
    shutil.rmtree(tmp, ignore_errors=True)


def unit_parse_agent():
    t = autorun.parse_agent((TEMPLATES / "agents" / "tester.md").read_text())
    check("parse_agent: tools, model and prompt", t["tools"][:2] == ["Read", "Grep"] and t["model"] == "sonnet"
          and t["prompt"].startswith("You write tests"))
    r = autorun.parse_agent((TEMPLATES / "agents" / "reviewer.md").read_text())
    check("parse_agent: reviewer cannot write or edit", {"Write", "Edit"} <= set(r.get("disallowedTools", [])))
    try:
        autorun.parse_agent("no frontmatter here")
        check("parse_agent: rejects a file without frontmatter", False)
    except ValueError:
        check("parse_agent: rejects a file without frontmatter", True)


def unit_interpret():
    tmp = Path(tempfile.mkdtemp(prefix="afk-int-"))
    r = autorun.Runner.__new__(autorun.Runner)
    r.ws = tmp

    def run(lines, code=0, timed_out=False, stderr=""):
        log = tmp / "x.jsonl"
        log.write_text("\n".join(json.dumps(l) if isinstance(l, dict) else l for l in lines) + "\n")
        err = tmp / "x.err"
        err.write_text(stderr)
        return r.interpret(code, timed_out, log, err)

    init = {"type": "system", "subtype": "init", "permissionMode": "auto", "apiKeySource": "none"}
    ok = {"type": "result", "subtype": "success", "is_error": False, "result": "done", "num_turns": 2}
    res = run([init, ok])
    check("interpret: success -> ok, and the init event is kept", res.status == "ok" and res.init.get("permissionMode") == "auto")
    check("interpret: error_max_turns -> max_turns (still usable)",
          run([{"type": "result", "subtype": "error_max_turns", "is_error": True}], 1).status == "max_turns")
    check("interpret: not logged in -> halt",
          run([{"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"}], 1).status == "halt")
    check("interpret: 'You've hit your weekly limit' text -> limit",
          run([{"type": "result", "subtype": "success", "is_error": True,
                "result": "You've hit your weekly limit · resets 11am (UTC)"}], 1).status == "limit")
    rl = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1900000000, "rateLimitType": "seven_day"}}
    res = run([init, rl], 1)
    check("interpret: a rejected rate_limit_event with no result -> limit with its reset time",
          res.status == "limit" and res.reset_at == 1900000000)
    allowed = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1900000000}}
    res = run([init, allowed, ok])
    check("interpret: an allowed rate_limit_event changes nothing", res.status == "ok" and res.reset_at is None)
    check("interpret: overloaded -> transient",
          run([{"type": "result", "subtype": "success", "is_error": True, "result": "API Error: Overloaded"}], 1).status == "transient")
    check("interpret: unknown failure -> error", run(["garbage"], 1, stderr="boom").status == "error")
    check("interpret: timeout wins", run([ok], 0, timed_out=True).status == "timeout")
    shutil.rmtree(tmp, ignore_errors=True)


def unit_ensure_excluded():
    tmp = Path(tempfile.mkdtemp(prefix="afk-ex-"))
    git_init(tmp / "r")
    (tmp / "r" / "SPEC.md").write_text("x")
    added = autorun.ensure_excluded(tmp / "r")
    again = autorun.ensure_excluded(tmp / "r")
    check("ensure_excluded: adds the lines once", len(added) == len(autorun.EXCLUDE_LINES) and again == [])
    check("ensure_excluded: SPEC.md disappears from git status", sh("git status --porcelain", tmp / "r") == "")
    sh("git worktree add -q ../wt", tmp / "r")
    (tmp / "wt" / "PROGRESS.md").write_text("x")
    autorun.ensure_excluded(tmp / "wt")
    check("ensure_excluded: works in a git worktree (.git is a file)", sh("git status --porcelain", tmp / "wt") == "")
    shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------- end to end

def e2e_happy_single():
    p = Proj("single")
    code, out = p.run()
    check("single: happy path exits 0", code == 0, out)
    check("single: slice is done and the milestone is complete", p.status_of("M0-1") == "done" and p.state().get("complete"))
    files = p.git(".", "show --name-only --format= autorun/M0").split()
    check("single: the commit holds the slice's files", "src/app.txt" in files and "tests/test_feature.txt" in files, files)
    leaked = [f for f in files if f.split("/")[0] in ("SPEC.md", "PLAN.md", "plan.json", "PROGRESS.md", "CLAUDE.md", "autorun", ".claude", "afk")]
    check("single: no workflow file is committed", not leaked, leaked)
    check("single: git status is clean after the run", p.git(".", "status --porcelain") == "")
    check("single: work happens on the branch autorun/M0", p.git(".", "rev-parse --abbrev-ref HEAD") == "autorun/M0")
    check("single: .git/info/exclude lists the workflow files", "/autorun/" in p.read(".git/info/exclude"))
    check("single: PROGRESS.md records the slice", "M0-1 done" in p.read("PROGRESS.md"))
    check("single: REPORT.md and INBOX.md are written", "M0-1 | done" in p.read("autorun/REPORT.md") and p.read("autorun/INBOX.md"))
    roles = [c["key"] for c in p.calls()]
    check("single: preflight, tester, builder, reviewer run in order", roles == ["preflight", "tester", "builder", "reviewer"], roles)
    argv = p.calls("builder")[0]["argv"]
    check("single: each step gets its agent inline (--agents) and the settings file",
          "builder" in json.loads(argv[argv.index("--agents") + 1]) and "--settings" in argv and "--permission-prompts" in argv)
    check("single: no LOCK is left behind", not (p.root / "autorun" / "LOCK").exists())
    p.cleanup()


def e2e_two_slices_single():
    p = Proj("single", slices=[slice_("M0-1"), slice_("M0-2", deps=["M0-1"], features=["F-02"])])
    code, out = p.run({"builder": [{"write": {"src/app.txt": "a"}}, {"write": {"src/two.txt": "b"}}]})
    check("single: the second slice is not blocked as 'dirty' by runner files",
          code == 0 and p.status_of("M0-2") == "done", out)
    check("single: one commit per slice", p.git(".", "rev-list --count main..autorun/M0") == "2")
    p.cleanup()


def e2e_workspace():
    p = Proj("workspace", repos=("api", "web"),
             slices=[slice_("M0-1", "api"), slice_("M0-2", "web", deps=["M0-1"])],
             milestone_gate={"api": ["test -f src/app.txt"], "web": ["test -f src/app.txt"]})
    code, out = p.run()
    check("workspace: both slices done in their repos", code == 0 and p.status_of("M0-1") == "done"
          and p.status_of("M0-2") == "done", out)
    check("workspace: each repo has its commit on autorun/M0",
          p.git("api", "rev-list --count main..autorun/M0") == "1" and p.git("web", "rev-list --count main..autorun/M0") == "1")
    check("workspace: the steps run inside the repo folders",
          [Path(c["cwd"]).name for c in p.calls("builder")] == ["api", "web"])
    check("workspace: milestone gate passes and the milestone is complete", p.state().get("complete") is True)
    p.cleanup()


def e2e_tester_false():
    p = Proj("single", slices=[slice_("M0-1", tester=False)])
    code, out = p.run()
    check("tester false: no tester step, slice done", not p.calls("tester") and p.status_of("M0-1") == "done", out)
    p.cleanup()


def e2e_gate_fail_then_fix():
    p = Proj("single")
    code, out = p.run({"builder": [{"write": {"src/wrong.txt": "x"}}, {"write": {"src/app.txt": "ok"}}]})
    st = p.state()["slices"]["M0-1"]
    check("gate fail: second round fixes it", code == 0 and st["status"] == "done" and st["rounds"] == 2, out)
    check("gate fail: the builder gets the gate output as feedback", "The gate failed" in p.calls("builder")[1]["prompt"])
    p.cleanup()


def e2e_failed_rounds_move_on():
    p = Proj("single", slices=[slice_("M0-1"), slice_("M0-2", gate=["test -f src/two.txt"])])
    code, out = p.run({"builder": [{"write": {"src/nothing.txt": "1"}}, {"write": {"src/nothing.txt": "2"}},
                                   {"write": {"src/two.txt": "x"}}]}, "--fix-rounds", "1")
    check("2 failed rounds: the slice fails", p.status_of("M0-1") == "failed", out)
    check("2 failed rounds: its work is stashed", "autorun-failed-M0-1" in p.git(".", "stash list"))
    check("2 failed rounds: the runner moves on to the next slice", p.status_of("M0-2") == "done")
    check("2 failed rounds: a run with a failed slice exits non-zero", code == 1)
    code, out = p.run({}, "--retry", "M0-1")
    check("--retry: a failed slice runs again and passes", p.status_of("M0-1") == "done", out)
    p.cleanup()


def e2e_scope():
    p = Proj("single")
    code, out = p.run({"builder": [{"write": {"src/app.txt": "a", "other/x.txt": "x"}}, {"delete": ["other/x.txt"]}]})
    check("scope: a file outside 'paths' is rejected, then fixed",
          p.status_of("M0-1") == "done" and "outside this slice's allowed paths" in p.calls("builder")[1]["prompt"], out)
    p.cleanup()


def e2e_secret():
    p = Proj("single")
    fake = "AKIA" + "Q" * 16  # built at run time so the repository holds no key-shaped string
    code, out = p.run({"builder": [{"write": {"src/app.txt": f"key={fake}"}}, {"write": {"src/app.txt": "clean"}}]})
    check("secrets: a key-shaped string is rejected, then fixed",
          p.status_of("M0-1") == "done" and "Possible secrets" in p.calls("builder")[1]["prompt"], out)
    p.cleanup()


def e2e_no_changes():
    p = Proj("single", slices=[slice_("M0-1", tester=False)])
    code, out = p.run({"builder": {"text": "nothing to do"}}, "--fix-rounds", "0")
    check("no changes: a step that changes nothing fails the slice", p.status_of("M0-1") == "failed", out)
    p.cleanup()


def e2e_review_fail_then_pass():
    p = Proj("single")
    code, out = p.run({"reviewer": [{"text": "FAIL\n1. src/app.txt | A1 | wrong"}, {"text": "PASS"}]})
    check("review: FAIL sends the builder back, then PASS commits",
          p.status_of("M0-1") == "done" and len(p.calls("builder")) == 2
          and "independent review said" in p.calls("builder")[1]["prompt"], out)
    p.cleanup()


def e2e_reviewer_edits():
    p = Proj("single")
    code, out = p.run({"reviewer": {"text": "PASS", "write": {"src/sneaky.txt": "x"}}})
    check("review: a reviewer that edits files halts the run", code == 1 and p.status_of("M0-1") == "failed"
          and "reviewer changed files" in p.read("autorun/runner.log"), out)
    p.cleanup()


def e2e_needs_input_and_answer():
    p = Proj("single")
    code, out = p.run({"builder": {"text": "NEEDS_INPUT: Which colour, red or blue?"}})
    check("needs input: the slice is blocked and the run exits 0", code == 0 and p.status_of("M0-1") == "blocked", out)
    check("needs input: the question is in INBOX.md", "Which colour" in p.read("autorun/INBOX.md"))
    time.sleep(0.05)
    (p.root / "autorun" / "answers").mkdir(parents=True, exist_ok=True)
    (p.root / "autorun" / "answers" / "M0-1.md").write_text("Blue.")
    code, out = p.run()
    check("answer file: the slice resumes and passes", p.status_of("M0-1") == "done", out)
    check("answer file: the answer reaches the prompt and PROGRESS.md",
          "OWNER ANSWER" in p.calls("builder")[-1]["prompt"] and "M0-1: Blue." in p.read("PROGRESS.md"))
    p.cleanup()


def e2e_human_signoff():
    p = Proj("single", slices=[slice_("M0-1"), {"id": "M0-2", "kind": "human", "depends_on": ["M0-1"],
                                                 "wait_for": ["autorun/signoff/ok.txt"]}])
    code, out = p.run()
    check("sign-off: the run stops and waits for the file", code == 0 and p.status_of("M0-2") == "pending"
          and "waiting for your sign-off" in out, out)
    (p.root / "autorun" / "signoff").mkdir(parents=True, exist_ok=True)
    (p.root / "autorun" / "signoff" / "ok.txt").write_text("ok")
    code, out = p.run()
    check("sign-off: the file completes the human slice and the milestone", p.status_of("M0-2") == "done"
          and p.state().get("complete"), out)
    p.cleanup()


def e2e_stop_file():
    p = Proj("single")
    (p.root / "autorun" / "STOP").write_text("")
    code, out = p.run()
    check("STOP file: nothing runs and the run exits 0", code == 0 and not p.calls() and "stopped" in out, out)
    p.cleanup()


def e2e_usage_limit():
    p = Proj("single")
    code, out = p.run({"builder": [{"rate_limit": {"status": "rejected", "resets_in": 5}, "no_result": True, "exit": 1},
                                   {"write": {"src/app.txt": "a"}}]})
    check("usage limit (rate_limit_event): waits, retries the step, finishes",
          p.status_of("M0-1") == "done" and len(p.calls("builder")) == 2
          and "usage or rate limit hit" in p.read("autorun/runner.log"), out)
    p2 = Proj("single")
    code, out = p2.run({"tester": [{"text": "You've hit your session limit · resets in 1 minutes", "is_error": True, "exit": 1},
                                   {}]})
    check("usage limit (message text): waits, retries, finishes", p2.status_of("M0-1") == "done" and len(p2.calls("tester")) == 2, out)
    p.cleanup()
    p2.cleanup()


def e2e_transient_and_max_turns():
    p = Proj("single")
    code, out = p.run({"builder": [{"text": "API Error: Overloaded", "is_error": True, "exit": 1}, {"write": {"src/app.txt": "a"}}]})
    check("transient error: retried after a pause", p.status_of("M0-1") == "done" and "retry 1/3" in out, out)
    p2 = Proj("single")
    code, out = p2.run({"tester": {"subtype": "error_max_turns", "is_error": True, "exit": 1,
                                   "write": {"tests/test_feature.txt": "t"}}})
    check("tester at max turns: its work is kept and the builder runs", p2.status_of("M0-1") == "done", out)
    p.cleanup()
    p2.cleanup()


def e2e_auth_halt():
    p = Proj("single")
    code, out = p.run({"builder": {"text": "Not logged in · Please run /login", "is_error": True, "exit": 1}})
    check("auth problem: the run halts with a clear message", code == 1 and "Stopped: auth" in p.read("autorun/REPORT.md"), out)
    p.cleanup()


def e2e_guard_file():
    p = Proj("single")
    before = p.read("SPEC.md")
    code, out = p.run({"builder": {"shell": ["echo changed >> SPEC.md"], "write": {"src/app.txt": "a"}}})
    check("guard: a step that edits SPEC.md halts the run", code == 1 and "modified SPEC.md" in out, out)
    check("guard: SPEC.md is restored", p.read("SPEC.md") == before)
    p.cleanup()


def e2e_dirty_repo():
    p = Proj("single")
    sh("git commit -q --allow-empty -m base", p.root)
    (p.root / "mine.txt").write_text("my own work")
    code, out = p.run()
    check("dirty repo: the runner refuses to touch your own changes", code == 1 and "uncommitted changes" in out
          and p.read("mine.txt") == "my own work" and not p.git(".", "stash list"), out)
    p.cleanup()


def e2e_interrupted():
    p = Proj("single")
    (p.root / "autorun" / "state-M0.json").write_text(json.dumps(
        {"slices": {"M0-1": {"status": "running", "rounds": 1, "steps": []}}, "cost": 0}))
    (p.root / "leftover.txt").write_text("half done")
    code, out = p.run()
    check("interrupted run: leftovers are stashed, the slice reruns", p.status_of("M0-1") == "done"
          and "autorun-interrupted-M0-1" in p.git(".", "stash list"), out)
    p.cleanup()


def e2e_only_and_max_slices():
    p = Proj("single", slices=[slice_("M0-1"), slice_("M0-2")])
    code, out = p.run({}, "--only", "M0-2")
    check("--only: runs just that slice", code == 0 and p.status_of("M0-2") == "done" and p.status_of("M0-1") == "pending", out)
    p2 = Proj("single", slices=[slice_("M0-1"), slice_("M0-2", gate=["test -f src/two.txt"])])
    code, out = p2.run({"builder": [{"write": {"src/app.txt": "a"}}, {"write": {"src/two.txt": "b"}}]}, "--max-slices", "1")
    check("--max-slices: stops after that many", code == 0 and p2.status_of("M0-1") == "done" and p2.status_of("M0-2") == "pending", out)
    p.cleanup()
    p2.cleanup()


def e2e_milestone_gate():
    p = Proj("single", milestone_gate={".": ["false"]})
    code, out = p.run()
    check("milestone gate: a failing command stops the run and keeps the milestone open",
          code == 1 and "milestone gate failed" in out and not p.state().get("complete"), out)
    p.cleanup()


def e2e_dry_run_and_check():
    p = Proj("single")
    code, out = p.run({}, "--dry-run")
    check("--dry-run: prints the plan and the step command, calls no model", code == 0 and "Example step command" in out
          and not p.calls(), out)
    code, out = p.run({}, "--check")
    check("--check: OK on a good project", code == 0 and out.strip().endswith("OK"), out)
    plan = json.loads(p.read("plan.json"))
    plan["slices"][0]["gate"] = ["sudo make install"]
    p.write_plan(plan)
    code, out = p.run({}, "--check")
    check("--check: reports plan errors and exits 1", code == 1 and "ERROR" in out and "dangerous" in out, out)
    p.cleanup()


def e2e_api_key():
    p = Proj("single")
    code, out = p.run({}, env={"ANTHROPIC_API_KEY": "test-placeholder"})
    check("API key: removed from every step's environment", p.status_of("M0-1") == "done"
          and not any(c["api_key"] for c in p.calls()), out)
    p2 = Proj("single")
    code, out = p2.run({}, "--allow-api-key", env={"ANTHROPIC_API_KEY": "test-placeholder"})
    check("API key: kept with --allow-api-key", all(c["api_key"] for c in p2.calls()) and p2.status_of("M0-1") == "done", out)
    p3 = Proj("single")
    code, out = p3.run({"preflight": {"init": {"apiKeySource": "apiKeyHelper"}}})
    check("preflight: an API key source other than the plan login halts", code == 1 and "billed through the API" in out, out)
    p.cleanup()
    p2.cleanup()
    p3.cleanup()


def e2e_preflight():
    p = Proj("single")
    code, out = p.run({"preflight": {"echo_claude_md": False, "text": "NONE\nREADY"}})
    check("preflight: halts when CLAUDE.md is not visible, and names folder trust", code == 1
          and "did not see this project's CLAUDE.md" in out and "trust" in out, out)
    p2 = Proj("single")
    code, out = p2.run({"preflight": {"init": {"permissionMode": "default"}}})
    check("preflight: halts when the permission mode is not the one asked for", code == 1
          and "permission mode 'default'" in out, out)
    p.cleanup()
    p2.cleanup()


def e2e_head_and_other_repo():
    p = Proj("single")
    code, out = p.run({"builder": {"shell": ["git commit -q --allow-empty -m sneaky"]}})
    check("safety: a step that commits (moves HEAD) halts the run", code == 1 and "moved HEAD" in out, out)
    p2 = Proj("workspace", repos=("api", "web"), slices=[slice_("M0-1", "api"), slice_("M0-2", "web")])
    code, out = p2.run({"builder": {"write": {"src/app.txt": "a", "../web/stray.txt": "x"}}})
    check("safety: a step that writes into another repo halts the run", code == 1 and "another repo: web" in out, out)
    p.cleanup()
    p2.cleanup()


def e2e_lock():
    p = Proj("single")
    (p.root / "autorun" / "LOCK").write_text(str(os.getpid()))
    code, out = p.run()
    check("LOCK: a second runner refuses to start", code == 1 and "Another runner" in out and not p.calls(), out)
    (p.root / "autorun" / "LOCK").write_text("999999")
    code, out = p.run()
    check("LOCK: a stale lock from a dead process is replaced", p.status_of("M0-1") == "done", out)
    p.cleanup()


def e2e_check_errors():
    p = Proj("single")
    sh("git add -f PROGRESS.md && git commit -q -m track", p.root)
    code, out = p.run({}, "--check")
    check("single repo: a tracked PROGRESS.md is an error", code == 1 and "tracked by git" in out, out)
    p2 = Proj("single")
    (p2.root / ".claude" / "agents" / "builder.md").unlink()
    code, out = p2.run({}, "--check")
    check("--check: a missing subagent file is an error", code == 1 and "builder.md is missing" in out, out)
    p3 = Proj("workspace", repos=("api",), slices=[slice_("M0-1", "api")])
    shutil.rmtree(p3.root / "api" / ".git")
    sh("git init -q -b main", p3.root / "api")
    code, out = p3.run({}, "--check")
    check("--check: a repo without commits is an error", code == 1 and "no commits" in out, out)
    for x in (p, p2, p3):
        x.cleanup()


def e2e_notify():
    p = Proj("single")
    target = p.tmp / "notified.txt"
    code, out = p.run({}, "--notify-cmd", f"cat > '{target}'")
    check("notify: the command gets a neutral message", target.exists() and "autorun M0: complete" in target.read_text(), out)
    p.cleanup()


# ------------------------------------------------------------------ afk.py

def afk_status_flow():
    tmp = Path(tempfile.mkdtemp(prefix="afk-st-"))
    out = subprocess.run([sys.executable, str(AFK), "status", "--dir", str(tmp)], capture_output=True, text=True).stdout
    check("status: an empty folder -> interview", "STEP: interview" in out and "/afk-build:start" in out, out)
    (tmp / "SPEC.md").write_text((TEMPLATES / "SPEC.md").read_text())
    out = subprocess.run([sys.executable, str(AFK), "status", "--dir", str(tmp)], capture_output=True, text=True).stdout
    check("status: a draft SPEC -> interview", "STEP: interview" in out and "draft" in out, out)
    shutil.rmtree(tmp, ignore_errors=True)

    p = Proj("single", scaffold_files=False)
    p.fake_claude_on_path()
    code, out = p.afk("status")
    check("status: a complete SPEC without project files -> scaffold", "STEP: scaffold" in out, out)
    (p.root / "plan.json").rename(p.tmp / "plan.json")
    code, out = p.afk("scaffold")
    check("scaffold: creates every project file", code == 0 and all((p.root / f).exists() for f in (
        "CLAUDE.md", "PROGRESS.md", "afk", "autorun/autorun.py", "autorun/settings.json", ".claude/agents/explore.md")), out)
    check("scaffold: the launcher is executable", os.access(p.root / "afk", os.X_OK))
    cm = p.read("CLAUDE.md")
    check("scaffold: CLAUDE.md carries the name, Never rules, stop-and-ask list and Definition of done",
          cm.startswith("# demo: working rules") and "Never add a package" in cm and "The spec is ambiguous" in cm
          and "test -f src/app.txt" in cm and "{{" not in cm, cm[:400])
    allow = json.loads(p.read("autorun/settings.json"))["permissions"]["allow"]
    check("scaffold: settings allow the Definition of done commands", "Bash(test -f src/app.txt)" in allow, allow)
    check("scaffold: single repo -> workflow files excluded, git status clean",
          "/CLAUDE.md" in p.read(".git/info/exclude") and p.git(".", "status --porcelain") == "")
    code, out = p.afk("status")
    check("status: set up but no plan -> plan", "STEP: plan" in out and "no plan.json" in out, out)
    code, out = p.afk("status", "--guide")
    check("status --guide: the plan step gets its guide and the plan.json template",
          "steps/plan.md" in out and "TEMPLATE templates/plan.json" in out and "<skill folder>" not in out, out[:300])
    (p.tmp / "plan.json").rename(p.root / "plan.json")
    plan = json.loads(p.read("plan.json"))
    plan["slices"][0]["repo"] = "missing-repo"
    p.write_plan(plan)
    code, out = p.afk("status")
    check("status: a plan that fails --check -> plan, with the errors", "STEP: plan" in out and "missing-repo" in out, out)
    plan["slices"][0]["repo"] = "."
    p.write_plan(plan)
    code, out = p.afk("status")
    check("status: a checked plan -> ready, with the supervised and overnight commands",
          "STEP: ready" in out and "./afk --only M0-1" in out and "THEN: Then the overnight run: ./afk" in out, out)
    state = p.root / "autorun" / "state-M0.json"
    state.write_text(json.dumps({"slices": {"M0-1": {"status": "blocked"}}}))
    (p.root / "autorun" / "INBOX.md").write_text("# Questions\n\n## M0-1\n\nWhich colour?\n")
    code, out = p.afk("status")
    check("status: a blocked slice -> needs-you, with INBOX and the answer file",
          "STEP: needs-you" in out and "autorun/answers/M0-1.md" in out and "Which colour" in out, out)
    state.write_text(json.dumps({"slices": {"M0-1": {"status": "failed"}}}))
    code, out = p.afk("status")
    check("status: a failed slice -> failed, with the retry command", "STEP: failed" in out and "--retry M0-1" in out, out)
    state.write_text(json.dumps({"slices": {"M0-1": {"status": "done"}}}))
    code, out = p.afk("status")
    check("status: all done but no gate pass -> gate", "STEP: gate" in out, out)
    state.write_text(json.dumps({"slices": {"M0-1": {"status": "done"}}, "complete": True}))
    code, out = p.afk("status")
    check("status: a complete milestone -> plan the next one, after merging", "STEP: plan" in out and "merge" in out, out)
    (p.root / "autorun" / "LOCK").write_text(str(os.getpid()))
    code, out = p.afk("status")
    check("status: a live LOCK -> running, with how to stop", "STEP: running" in out and "autorun/STOP" in out, out)
    (p.root / "autorun" / "LOCK").unlink()
    before = p.read("CLAUDE.md")
    (p.root / "CLAUDE.md").write_text("# mine\n")
    code, out = p.afk("scaffold")
    check("scaffold: never overwrites an existing file", p.read("CLAUDE.md") == "# mine\n" and "kept     CLAUDE.md" in out
          and before != "# mine\n", out)
    p.cleanup()


def afk_guide_and_show():
    tmp = Path(tempfile.mkdtemp(prefix="afk-guide-"))

    def run(*a):
        return subprocess.run([sys.executable, str(AFK), *a, "--dir", str(tmp)], capture_output=True, text=True)

    out = run("status", "--guide").stdout
    check("status --guide: the interview gets its guide and the SPEC template, nothing else",
          "GUIDE for this step (steps/interview.md)" in out and "TEMPLATE templates/SPEC.md" in out
          and "steps/plan.md" not in out, out[:300])
    r = run("show", "agents/reviewer.md")
    check("show: prints a template", r.returncode == 0 and r.stdout.startswith("---\nname: reviewer"))
    r = run("show", "../scripts/afk.py")
    check("show: refuses paths outside the templates", r.returncode == 1 and "No template named" in r.stdout)
    shutil.rmtree(tmp, ignore_errors=True)


def afk_human_waiting():
    p = Proj("single", slices=[slice_("M0-1"), {"id": "M0-2", "kind": "human", "depends_on": ["M0-1"],
                                                 "wait_for": ["autorun/signoff/ok.txt"]}])
    p.fake_claude_on_path()
    shutil.copy(RUNNER, p.root / "autorun" / "autorun.py")
    shutil.copy(TEMPLATES / "afk", p.root / "afk")
    (p.root / "autorun" / "state-M0.json").write_text(json.dumps({"slices": {"M0-1": {"status": "done"}, "M0-2": {"status": "pending"}}}))
    code, out = p.afk("status")
    check("status: a pending sign-off -> needs-you, with the file to create",
          "STEP: needs-you" in out and "autorun/signoff/ok.txt" in out, out)
    p.cleanup()


def afk_workspace_paths():
    p = Proj("workspace", repos=("api", "web"), slices=[slice_("M0-1", "api")], scaffold_files=False)
    p.fake_claude_on_path()
    code, out = p.afk("scaffold", cwd=p.root / "api")
    check("scaffold from inside a repo: files go to the workspace root, not the repo",
          (p.root / "CLAUDE.md").exists() and not (p.root / "api" / "CLAUDE.md").exists()
          and "| `api` |" in p.read("CLAUDE.md"), out)
    check("scaffold in a workspace: repos stay untouched", p.git("api", "status --porcelain") == "")
    code, out = p.afk("status", cwd=p.root / "api")
    check("status from inside a repo: commands point at ../afk", "../afk --only M0-1" in out, out)
    p.cleanup()


def afk_copied_skill_name():
    tmp = Path(tempfile.mkdtemp(prefix="afk-copy-"))
    shutil.copytree(SKILL, tmp / "afk-build")
    out = subprocess.run([sys.executable, str(tmp / "afk-build" / "scripts" / "afk.py"), "status", "--dir", str(tmp)],
                         capture_output=True, text=True).stdout
    check("copied skill: commands name /afk-build, the folder's name", "Run /afk-build " in out, out)
    shutil.rmtree(tmp, ignore_errors=True)


def example_hello_cli():
    tmp = Path(tempfile.mkdtemp(prefix="afk-hello-"))
    root = tmp / "hello"
    shutil.copytree(REPO / "examples" / "hello-cli", root)
    sh("git init -q -b main && git add README.md .gitignore && git commit -q -m 'Initial commit'", root)
    p = subprocess.run([sys.executable, str(AFK), "scaffold", "--dir", str(root)], capture_output=True, text=True)
    c = subprocess.run([sys.executable, str(root / "autorun" / "autorun.py"), "--workspace", str(root), "--check",
                        "--claude-bin", str(MOCK)], capture_output=True, text=True)
    check("example hello-cli: scaffold plus --check pass with no warnings",
          p.returncode == 0 and c.returncode == 0 and "warning" not in c.stdout.replace("warning: added", ""), p.stdout + c.stdout)
    scen = tmp / "s.json"
    scen.write_text(json.dumps({"tester": {"write": {"tests/__init__.py": "", "tests/test_hello.py": (
        "import unittest\nfrom hello import greet\n\nclass T(unittest.TestCase):\n"
        "    def test_F01_A1(self):\n        self.assertEqual(greet('Ada'), 'Hello, Ada!')\n")}},
        "builder": {"write": {"hello.py": "def greet(name=None):\n    return f'Hello, {(name or \"\").strip() or \"world\"}!'\n"}}}))
    r = subprocess.run([sys.executable, str(root / "autorun" / "autorun.py"), "--workspace", str(root), "--claude-bin",
                        str(MOCK), "--only", "M0-1"], capture_output=True, text=True,
                       env=dict(os.environ, MOCK_SCENARIO=str(scen), AUTORUN_SLEEP_SCALE="0.001", AUTORUN_NO_DESKTOP_NOTIFY="1"))
    st = json.loads((root / "autorun" / "state-M0.json").read_text())
    check("example hello-cli: slice M0-1 runs end to end with the mock", r.returncode == 0
          and st["slices"]["M0-1"]["status"] == "done", r.stdout[-800:])
    shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ static

def static_checks():
    skill_md = (SKILL / "SKILL.md").read_text()
    front = skill_md.split("---")[1]
    check("SKILL.md: well under 500 lines, with description and disable-model-invocation",
          len(skill_md.splitlines()) < 150 and "description:" in front and "disable-model-invocation: true" in front)
    check("SKILL.md: no name field, so the folder name sets the command", not re.search(r"^name:", front, re.M))
    refs = re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w./-]+)", skill_md)
    check("SKILL.md: every referenced skill file exists", refs and all((SKILL / r.rstrip("`.")).exists() for r in refs), refs)
    texts = {f: f.read_text() for f in SKILL.rglob("*") if f.is_file() and f.suffix in (".md", ".py", ".json", "")}
    homes = ["/" + d + "/" for d in ("Users", "home")]  # built at run time so this file holds no home path
    outside = [str(f.relative_to(SKILL)) for f, t in texts.items() if any(h in t for h in homes) or "../../" in t]
    check("skill folder: self-contained (no absolute or outside paths)", not outside, outside)
    for f in sorted(SCRIPTS.glob("*.py")) + [MOCK, Path(__file__)]:
        try:
            ast.parse(f.read_text(), feature_version=(3, 8))
            ok = True
        except SyntaxError as e:
            ok = e
        check(f"python 3.8 syntax: {f.name}", ok is True, ok)
    check("launcher template: valid POSIX sh", subprocess.run(["sh", "-n", str(TEMPLATES / "afk")]).returncode == 0)
    secs = autorun.spec_sections((TEMPLATES / "SPEC.md").read_text())
    want = [str(i) for i in range(1, 11)] + [f"3.{i}" for i in range(1, 8)] + ["F-01"]
    check("SPEC template: every stable token parses", all(t in secs for t in want), [t for t in want if t not in secs])
    check("SPEC template: starts as a draft", "Status:** DRAFT" in (TEMPLATES / "SPEC.md").read_text())
    names = {autorun.parse_agent((TEMPLATES / "agents" / f).read_text()) and
             re.search(r"^name: (\S+)", (TEMPLATES / "agents" / f).read_text(), re.M).group(1)
             for f in ("tester.md", "builder.md", "reviewer.md", "explore.md")}
    check("agent templates: tester, builder, reviewer, Explore", names == {"tester", "builder", "reviewer", "Explore"}, names)
    ex = autorun.parse_agent((TEMPLATES / "agents" / "explore.md").read_text())
    check("agent templates: Explore is read-only (no Bash, Edit or Write)", set(ex["tools"]) == {"Read", "Grep", "Glob"})
    deny = json.loads((TEMPLATES / "settings.json").read_text())["permissions"]["deny"]
    check("settings template: denies push, commit, reset and sudo",
          all(r in deny for r in ("Bash(git push *)", "Bash(git commit *)", "Bash(git reset *)", "Bash(sudo *)")))
    tmp = Path(tempfile.mkdtemp(prefix="afk-pt-"))
    git_init(tmp)
    e, _ = autorun.validate_plan(json.loads((TEMPLATES / "plan.json").read_text()), tmp, secs)
    check("plan template: validates without errors", not e, e)
    shutil.rmtree(tmp, ignore_errors=True)
    mk = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    pl = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text())
    check("manifests: names, root source and version 0.1.0 agree",
          mk["name"] == "afk-build" and mk["plugins"][0]["name"] == pl["name"] == "afk-build"
          and mk["plugins"][0]["source"] == "./" and pl["version"] == "0.1.0" and mk["plugins"][0].get("version", "0.1.0") == "0.1.0")
    readme = (REPO / "README.md").read_text()
    check("README: 150 lines or fewer", len(readme.splitlines()) <= 150, len(readme.splitlines()))
    links = re.findall(r'(?:\]\(|src="|href=")([^)"#\s]+)', readme)
    local = [l for l in links if not l.startswith(("http://", "https://", "mailto:"))]
    missing = [l for l in local if not (REPO / l).exists()]
    check("README: every relative link and image exists", local and not missing, missing)
    icon = (REPO / ".claude-plugin" / "icon.png").read_bytes()
    w, h = int.from_bytes(icon[16:20], "big"), int.from_bytes(icon[20:24], "big")
    check("plugin icon: a square PNG of 512 to 2048 px", icon[:8] == b"\x89PNG\r\n\x1a\n" and w == h and 512 <= w <= 2048, (w, h))
    check("mock: executable", os.access(MOCK, os.X_OK))


GROUPS = [unit_spec_sections, unit_path_matches, unit_parse_reset, unit_validate_plan, unit_parse_agent, unit_interpret,
          unit_ensure_excluded, e2e_happy_single, e2e_two_slices_single, e2e_workspace, e2e_tester_false,
          e2e_gate_fail_then_fix, e2e_failed_rounds_move_on, e2e_scope, e2e_secret, e2e_no_changes,
          e2e_review_fail_then_pass, e2e_reviewer_edits, e2e_needs_input_and_answer, e2e_human_signoff, e2e_stop_file,
          e2e_usage_limit, e2e_transient_and_max_turns, e2e_auth_halt, e2e_guard_file, e2e_dirty_repo, e2e_interrupted,
          e2e_only_and_max_slices, e2e_milestone_gate, e2e_dry_run_and_check, e2e_api_key, e2e_preflight,
          e2e_head_and_other_repo, e2e_lock, e2e_check_errors, e2e_notify, afk_status_flow, afk_guide_and_show, afk_human_waiting,
          afk_workspace_paths, afk_copied_skill_name, example_hello_cli, static_checks]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", help="run only groups whose name contains this text")
    args = ap.parse_args()
    started = time.time()
    for g in GROUPS:
        if args.k and args.k not in g.__name__:
            continue
        try:
            g()
        except Exception as e:  # a crash in a group is a failure, not a stop
            check(f"{g.__name__}: ran without crashing", False, repr(e))
    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed in {time.time() - started:.0f}s")
    for name in FAILED:
        print("FAILED:", name)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
