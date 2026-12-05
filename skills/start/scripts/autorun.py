#!/usr/bin/env python3
"""
autorun.py: unattended slice runner (part of afk-build).

It runs one milestone from plan.json, one slice at a time. Every step is a fresh
`claude -p --agent <role>` call (tester, builder, reviewer). The runner itself,
not the model, runs the gate commands, checks scope and secrets, commits to a
review branch, tracks state, and decides what happens next. It stops and tells
you when it needs input. It never pushes.

Two layouts work: a workspace folder above several git repos, or a single repo
(slices then use "repo": "."). Standard library only (Python 3.8+).
Run `python3 autorun.py --help`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROLES = ("tester", "builder", "reviewer")
DEFAULT_STEP = {
    "tester": {"model": "sonnet", "max_turns": 40, "timeout_min": 45},
    "builder": {"model": "sonnet", "max_turns": 80, "timeout_min": 90},
    "reviewer": {"model": "opus", "max_turns": 40, "timeout_min": 45},
}
MIN_CLAUDE = (2, 1, 259)  # --permission-prompts needs this version

HALT_RE = re.compile(
    r"(not logged in|please run /login|authentication[_ ]failed|invalid api key|"
    r"account[_ ]on[_ ]hold|organization not allowed|billing[_ ]error|credit balance)", re.I)
LIMIT_RE = re.compile(
    r"(usage limit|limit reached|rate[_ ]limit|too many requests|\b429\b|quota|"
    r"hit your .{0,25}limit|resets?\s+(at|in|\d)|5-hour|weekly limit)", re.I)
TRANSIENT_RE = re.compile(
    r"(overloaded|server[_ ]error|\b50[0-9]\b|econnreset|socket hang|network|"
    r"temporarily|timed out|connection (reset|refused|closed))", re.I)
RESET_AT_RE = re.compile(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)
RESET_IN_RE = re.compile(r"resets?\s+in\s+(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", re.I)
NEEDS_INPUT_RE = re.compile(r"NEEDS_INPUT:\s*(.*)", re.S)
DANGEROUS_GATE_RE = re.compile(
    r"(\bsudo\b|git\s+push|git\s+reset\s+--hard|rm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME)|"
    r"(curl|wget)[^|]*\|\s*(ba|z)?sh|\bdd\s+if=|\bmkfs\b)", re.I)
SECRET_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
]
# Files the steps must never change. Checked around every step and restored if touched.
GUARD_FILES = ("SPEC.md", "CLAUDE.md", "PLAN.md", "PROGRESS.md", "autorun/settings.json")
# Single-repo layout: workflow files that live inside the repo but must stay out of git.
EXCLUDE_LINES = ("/autorun/", "/afk", "/SPEC.md", "/PLAN.md", "/plan.json", "/PROGRESS.md",
                 "/CLAUDE.md", "/.claude/agents/")
RUNNER_WRITES = ("PROGRESS.md", "autorun")  # must not be tracked by git in a single repo
OK_RATE_STATUS = ("allowed", "allowed_warning")
SLEEP_SCALE = float(os.environ.get("AUTORUN_SLEEP_SCALE", "1"))


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Halt(Exception):
    """Stops the whole run. kind is a short machine word, message is for humans."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ---------------------------------------------------------------- git helpers

def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise Halt("git", f"git {' '.join(args)} failed in {Path(repo).name}: {p.stderr.strip()}")
    return p


def status_entries(repo):
    out = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    parts = out.split("\0")
    entries, i = [], 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if not e:
            continue
        xy, path = e[:2], e[3:]
        if xy[0] in "RC":
            i += 1  # skip the original path of a rename or copy
        entries.append((xy, path))
    return entries


def fingerprint(repo) -> str:
    h = hashlib.sha1()
    for xy, p in sorted(status_entries(repo), key=lambda t: t[1]):
        h.update(xy.encode() + b"\0" + p.encode() + b"\0")
        f = Path(repo) / p
        if f.is_file():
            try:
                h.update(hashlib.sha1(f.read_bytes()).digest())
            except OSError:
                pass
    return h.hexdigest()


def head_of(repo) -> str:
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()
    sha = git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False).stdout.strip()
    return f"{branch}@{sha}"


def path_matches(path: str, pattern: str) -> bool:
    pattern = pattern.strip()
    if pattern.endswith("/**") or pattern.endswith("/"):
        prefix = pattern[:-3] if pattern.endswith("/**") else pattern[:-1]
        return path == prefix or path.startswith(prefix + "/")
    return fnmatch.fnmatchcase(path, pattern)


def ensure_excluded(repo) -> list:
    """Single-repo layout: add the workflow files to .git/info/exclude. Returns the lines added."""
    rel = git(repo, "rev-parse", "--git-path", "info/exclude").stdout.strip()
    path = Path(rel) if Path(rel).is_absolute() else Path(repo) / rel
    have = path.read_text().splitlines() if path.exists() else []
    add = [line for line in EXCLUDE_LINES if line not in have]
    if add:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(have + ["# afk-build workflow files (local only)"] + add) + "\n"
        path.write_text(text.lstrip("\n"))
    return add


# ----------------------------------------------------------------- spec packs

HEAD_RE = re.compile(r"^(#{2,4})\s+(.*)$")


def spec_sections(text: str) -> dict:
    """Map a heading token (F-17, 3.8, 6.1, 5 ...) to that section's text."""
    lines = text.splitlines()
    heads, in_code = [], False
    for i, line in enumerate(lines):
        if line.startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        m = HEAD_RE.match(line)
        if m:
            title = m.group(2).strip()
            tok = title.split()[0].rstrip(".:") if title else ""
            heads.append((i, len(m.group(1)), tok))
    sections = {}
    for k, (i, level, tok) in enumerate(heads):
        end = len(lines)
        for j in range(k + 1, len(heads)):
            if heads[j][1] <= level:
                end = heads[j][0]
                break
        if tok and tok not in sections:
            sections[tok] = "\n".join(lines[i:end]).strip()
    return sections


def parse_agent(text: str) -> dict:
    """Turn a subagent markdown file into the JSON shape `claude --agents` takes."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        raise ValueError("no frontmatter between --- lines")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    agent = {"description": meta.get("description", ""), "prompt": m.group(2).strip()}
    for k in ("tools", "disallowedTools"):
        if meta.get(k):
            agent[k] = [t.strip() for t in meta[k].split(",") if t.strip()]
    if meta.get("model"):
        agent["model"] = meta["model"]
    return agent


RESET_EPOCH_RE = re.compile(r"limit reached\|(\d{10})", re.I)
TZ_RE = re.compile(r"\(([A-Za-z_]+/[A-Za-z_]+(?:/[A-Za-z_]+)?|UTC|GMT)\)")


def parse_reset_seconds(text: str, ref=None):
    """Seconds to wait (plus a 2 minute margin) from a usage-limit message, or None."""
    m = RESET_EPOCH_RE.search(text)
    if m:
        return max(0.0, int(m.group(1)) - time.time()) + 120
    m = RESET_IN_RE.search(text)
    if m:
        n = int(m.group(1))
        unit = m.group(2).lower()
        return n * (3600 if unit.startswith("h") else 60) + 120
    m = RESET_AT_RE.search(text)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap:
        h = h % 12 + (12 if ap.lower() == "pm" else 0)
    if h > 23 or mi > 59:
        return None
    tz = None
    t = TZ_RE.search(text[m.end():m.end() + 60])
    if t and t.group(1) in ("UTC", "GMT"):
        tz = dt.timezone.utc
    elif t:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(t.group(1))
        except Exception:
            tz = None
    if ref is None:
        ref = dt.datetime.now(tz)
    elif tz is not None and ref.tzinfo is not None:
        ref = ref.astimezone(tz)
    target = ref.replace(hour=h, minute=mi, second=0, microsecond=0)
    if target <= ref:
        target += dt.timedelta(days=1)
    return (target - ref).total_seconds() + 120


# --------------------------------------------------------------- plan checking

def validate_plan(plan: dict, ws: Path, sections: dict):
    errors, warnings = [], []
    if not isinstance(plan.get("milestone"), str) or not plan["milestone"]:
        errors.append("plan.milestone must be a non-empty string")
    slices = plan.get("slices")
    if not isinstance(slices, list) or not slices:
        errors.append("plan.slices must be a non-empty list")
        return errors, warnings
    ids = [s.get("id") for s in slices]
    if len(set(ids)) != len(ids):
        errors.append("slice ids must be unique")
    for s in slices:
        sid = s.get("id", "?")
        kind = s.get("kind", "build")
        if kind not in ("build", "human"):
            errors.append(f"{sid}: kind must be 'build' or 'human'")
        for d in s.get("depends_on", []):
            if d not in ids:
                errors.append(f"{sid}: depends_on unknown slice {d}")
        if kind == "human":
            if not s.get("wait_for"):
                errors.append(f"{sid}: a human slice needs wait_for (files that show you signed off)")
            continue
        repo = ws / s.get("repo", "")
        if not s.get("repo") or not (repo / ".git").exists():
            errors.append(f"{sid}: repo '{s.get('repo')}' is not a git repository under {ws}")
        if not s.get("features"):
            errors.append(f"{sid}: features list is empty")
        if "tester" in s and not isinstance(s["tester"], bool):
            errors.append(f"{sid}: tester must be true or false")
        gate = s.get("gate")
        if not gate or not all(isinstance(c, str) and c.strip() for c in gate):
            errors.append(f"{sid}: gate must be a non-empty list of shell commands")
        for c in gate or []:
            if DANGEROUS_GATE_RE.search(c):
                errors.append(f"{sid}: gate command looks dangerous: {c}")
        if not s.get("paths"):
            warnings.append(f"{sid}: no 'paths' list, so the scope check is skipped for this slice")
        for tok in list(s.get("features", [])) + list(s.get("spec_refs", [])):
            if tok not in sections:
                warnings.append(f"{sid}: spec section '{tok}' not found in SPEC.md")
    for repo, cmds in (plan.get("milestone_gate") or {}).items():
        if not (ws / repo / ".git").exists():
            errors.append(f"milestone_gate: '{repo}' is not a git repository under {ws}")
        for c in cmds:
            if DANGEROUS_GATE_RE.search(c):
                errors.append(f"milestone_gate: command looks dangerous: {c}")
    # cycle check
    deps = {s["id"]: s.get("depends_on", []) for s in slices if "id" in s}
    state = {}

    def visit(n, stack):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            errors.append("dependency cycle: " + " -> ".join(stack + [n]))
            return
        state[n] = 1
        for m in deps.get(n, []):
            if m in deps:
                visit(m, stack + [n])
        state[n] = 2

    for n in deps:
        visit(n, [])
    return errors, warnings


# ------------------------------------------------------------------------ runner

class StepResult:
    def __init__(self):
        self.status = "error"  # ok | max_turns | limit | transient | halt | timeout | error
        self.text = ""
        self.cost = 0.0
        self.turns = 0
        self.denials = []
        self.exit_code = None
        self.blob = ""
        self.log = ""
        self.init = {}
        self.reset_at = None  # epoch from a rejected rate_limit_event

    @property
    def usable(self):
        return self.status in ("ok", "max_turns")

    @property
    def needs_input(self):
        if not self.usable:
            return None
        m = NEEDS_INPUT_RE.search(self.text or "")
        return m.group(1).strip() if m else None


class Runner:
    def __init__(self, args):
        self.args = args
        self.ws = Path(args.workspace).expanduser().resolve()
        self.auto = self.ws / "autorun"
        self.plan_path = Path(args.plan).expanduser() if args.plan else self.ws / "plan.json"
        self.plan = json.loads(self.plan_path.read_text())
        self.spec_text = (self.ws / "SPEC.md").read_text() if (self.ws / "SPEC.md").exists() else ""
        self.sections = spec_sections(self.spec_text)
        self.slices = {s["id"]: s for s in self.plan["slices"]}
        self.order = [s["id"] for s in self.plan["slices"]]
        self.state_path = self.auto / f"state-{self.plan['milestone']}.json"
        self.state = {"slices": {}, "cost": 0.0}
        self.start = time.time()
        self.waited = 0.0
        self.child = None
        self.cost_run = 0.0
        self.slices_run = 0
        self.step_cfg = {r: dict(DEFAULT_STEP[r]) for r in ROLES}
        if args.builder_model:
            self.step_cfg["builder"]["model"] = args.builder_model
        if args.reviewer_model:
            self.step_cfg["reviewer"]["model"] = args.reviewer_model
        if args.tester_model:
            self.step_cfg["tester"]["model"] = args.tester_model
        self.claude = args.claude_bin or os.environ.get("AUTORUN_CLAUDE") or "claude"
        self.settings = self.auto / "settings.json"
        self.branch = f"autorun/{self.plan['milestone']}"
        self.single = (self.ws / ".git").exists()
        self.repos = sorted({s["repo"] for s in self.plan["slices"] if s.get("repo")}
                            | set(self.plan.get("milestone_gate") or {}))
        self.lock = self.auto / "LOCK"

    # ---- logging and state
    def log(self, msg):
        line = f"[{now()}] {msg}"
        print(line, flush=True)
        self.auto.mkdir(parents=True, exist_ok=True)
        with open(self.auto / "runner.log", "a") as f:
            f.write(line + "\n")

    def load_state(self):
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text())
        for sid in self.order:
            self.state["slices"].setdefault(sid, {"status": "pending", "rounds": 0, "steps": []})

    def save_state(self):
        self.auto.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.state_path)

    def st(self, sid):
        return self.state["slices"][sid]

    # ---- one runner at a time
    def take_lock(self):
        self.auto.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(str(self.lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return True
            except FileExistsError:
                try:
                    pid = int(self.lock.read_text().strip() or "0")
                    os.kill(pid, 0)
                    return False  # another runner is alive
                except (ValueError, ProcessLookupError):
                    self.lock.unlink()  # stale lock from a crashed run
                except PermissionError:
                    return False
        return False

    def release_lock(self):
        try:
            if self.lock.read_text().strip() == str(os.getpid()):
                self.lock.unlink()
        except OSError:
            pass

    # ---- stop, time, budget
    def check_stop(self):
        if (self.auto / "STOP").exists():
            raise Halt("stopped", "STOP file found in autorun/. Delete it to run again.")

    def check_limits(self):
        hours = (time.time() - self.start) / 3600
        if hours > self.args.max_hours:
            raise Halt("time", f"Reached the --max-hours limit ({self.args.max_hours}).")
        if self.args.budget_usd and self.cost_run >= self.args.budget_usd:
            raise Halt("budget", f"Reached the --budget-usd soft cap (estimated ${self.cost_run:.2f}).")
        if self.args.max_slices and self.slices_run >= self.args.max_slices:
            raise Halt("slices", f"Ran {self.slices_run} slices (--max-slices).")

    def sleep(self, seconds):
        end = time.time() + seconds * SLEEP_SCALE
        while time.time() < end:
            self.check_stop()
            time.sleep(min(5, max(0.01, end - time.time())))

    # ---- guards: workflow files, HEAD and the other repos must not change during a step
    def guard_paths(self):
        paths = [self.ws / n for n in GUARD_FILES] + [self.plan_path, Path(__file__).resolve()]
        paths += sorted((self.ws / ".claude" / "agents").glob("*.md"))
        return list(dict.fromkeys(paths))

    def snapshot(self, repo):
        files = {p: (p.read_bytes() if p.exists() else None) for p in self.guard_paths()}
        others = {r: fingerprint(self.ws / r) for r in self.repos if (self.ws / r).resolve() != Path(repo).resolve()}
        return {"files": files, "head": head_of(repo), "others": others}

    def verify(self, before, repo):
        changed = []
        for p, data in before["files"].items():
            cur = p.read_bytes() if p.exists() else None
            if cur != data:
                changed.append(p.name)
                if data is None:
                    p.unlink()
                else:
                    p.write_bytes(data)
        if changed:
            raise Halt("safety", f"A step modified {', '.join(changed)}; restored the previous version. "
                                 "Check the logs.")
        if head_of(repo) != before["head"]:
            raise Halt("safety", f"A step moved HEAD in {Path(repo).name} (commit, reset or checkout). "
                                 "Only the runner may do that. Check the logs and `git reflog`.")
        touched = [r for r, fp in before["others"].items() if fingerprint(self.ws / r) != fp]
        if touched:
            raise Halt("safety", f"A step changed files in another repo: {', '.join(touched)}. Check the logs.")

    # ---- claude invocation
    def agent_json(self, role):
        return parse_agent((self.ws / ".claude" / "agents" / f"{role}.md").read_text())

    def build_cmd(self, role, prompt, max_turns=None):
        cfg = self.step_cfg[role]
        # Agents are passed inline: files in a workspace folder above a repo are not discovered.
        cmd = [self.claude, "-p", prompt, "--agents", json.dumps({role: self.agent_json(role)}),
               "--agent", role, "--model", cfg["model"],
               "--permission-mode", self.args.mode, "--permission-prompts", "none",
               "--max-turns", str(max_turns or cfg["max_turns"]),
               "--output-format", "stream-json", "--verbose"]
        if self.settings.exists():
            cmd += ["--settings", str(self.settings)]
        return cmd

    def child_env(self):
        env = os.environ.copy()
        if not self.args.allow_api_key:
            for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
                env.pop(k, None)
        env.setdefault("BASH_DEFAULT_TIMEOUT_MS", "600000")
        env["GIT_TERMINAL_PROMPT"] = "0"
        return env

    def kill_child(self, p):
        for sig, wait in ((signal.SIGINT, 20), (signal.SIGTERM, 10), (signal.SIGKILL, 5)):
            try:
                os.killpg(p.pid, sig)
            except (ProcessLookupError, PermissionError):
                return
            end = time.time() + wait
            while time.time() < end:
                if p.poll() is not None:
                    return
                time.sleep(0.2)

    def spawn(self, cmd, cwd, log_path, timeout_s):
        log_path.parent.mkdir(parents=True, exist_ok=True)
        err_path = log_path.with_suffix(".err")
        timed_out = False
        with open(log_path, "w") as out, open(err_path, "w") as err:
            p = subprocess.Popen(cmd, cwd=str(cwd), env=self.child_env(), stdout=out, stderr=err,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
            self.child = p
            started = time.time()
            try:
                while True:
                    try:
                        p.wait(timeout=2)
                        break
                    except subprocess.TimeoutExpired:
                        if time.time() - started > timeout_s:
                            timed_out = True
                            self.kill_child(p)
                            break
            except KeyboardInterrupt:
                self.kill_child(p)
                raise
            finally:
                self.child = None
        return p.returncode, timed_out, err_path

    def interpret(self, code, timed_out, log_path, err_path) -> StepResult:
        r = StepResult()
        r.exit_code, r.log = code, str(log_path.relative_to(self.ws))
        result, others = None, []
        for line in log_path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                others.append(line)
                continue
            if not isinstance(o, dict):
                continue
            if o.get("type") == "result":
                result = o
            elif o.get("type") == "system" and o.get("subtype") == "init":
                r.init = o
            elif o.get("type") == "system" and o.get("subtype") == "api_retry":
                others.append("api_retry:" + str(o.get("error")))
            elif o.get("type") == "rate_limit_event":
                info = o.get("rate_limit_info") or {}
                if info.get("status") not in OK_RATE_STATUS and info.get("resetsAt"):
                    r.reset_at = float(info["resetsAt"])
                    others.append(f"rate limit {info.get('status')} ({info.get('rateLimitType')})")
        stderr = err_path.read_text(errors="replace")[-2000:] if err_path.exists() else ""
        if result:
            r.text = result.get("result") or ""
            r.cost = float(result.get("total_cost_usd") or 0.0)
            r.turns = int(result.get("num_turns") or 0)
            r.denials = result.get("permission_denials") or []
        r.blob = "\n".join([r.text, stderr, "\n".join(others[-20:])])
        if timed_out:
            r.status = "timeout"
        elif result and code == 0 and not result.get("is_error") and result.get("subtype", "success") == "success":
            r.status = "ok"
        elif result and result.get("subtype") == "error_max_turns":
            r.status = "max_turns"
        elif r.reset_at:
            r.status = "limit"
        elif HALT_RE.search(r.blob):
            r.status = "halt"
        elif LIMIT_RE.search(r.blob):
            r.status = "limit"
        elif TRANSIENT_RE.search(r.blob):
            r.status = "transient"
        else:
            r.status = "error"
        return r

    def next_log_index(self, sid):
        d = self.auto / "logs" / sid
        return len(list(d.glob("*.jsonl"))) + 1 if d.exists() else 1

    def run_step(self, role, s, prompt, label, cwd, max_turns=None, record=True) -> StepResult:
        transient = 0
        while True:
            self.check_stop()
            self.check_limits()
            n = self.next_log_index(s["id"])
            log_path = self.auto / "logs" / s["id"] / f"{n:02d}-{role}-{label}.jsonl"
            timeout_s = self.step_cfg[role]["timeout_min"] * 60 * float(os.environ.get("AUTORUN_TIMEOUT_SCALE", "1"))
            self.log(f"{s['id']}: {role} ({label}) starting")
            before = self.snapshot(cwd)
            code, timed_out, err_path = self.spawn(self.build_cmd(role, prompt, max_turns), cwd, log_path, timeout_s)
            self.verify(before, cwd)
            res = self.interpret(code, timed_out, log_path, err_path)
            self.cost_run += res.cost
            self.state["cost"] = self.state.get("cost", 0.0) + res.cost
            if record:
                self.st(s["id"])["steps"].append(
                    {"role": role, "label": label, "status": res.status, "cost": round(res.cost, 4),
                     "turns": res.turns, "log": res.log, "denials": len(res.denials), "at": now()})
                self.save_state()
            self.log(f"{s['id']}: {role} ({label}) -> {res.status} "
                     f"(turns {res.turns}, est ${res.cost:.2f}, denials {len(res.denials)})")
            if res.status == "halt":
                raise Halt("auth", "Claude Code reported an authentication or billing problem. "
                                   "Run `claude`, check /login, then start the runner again.\n" + res.blob[-400:])
            if res.status == "limit":
                if res.reset_at:
                    secs = max(0.0, res.reset_at - time.time()) + 120
                else:
                    secs = parse_reset_seconds(res.blob) or 1800
                secs = min(max(secs, 60), 6 * 3600)
                self.waited += secs
                if self.waited > self.args.max_wait_hours * 3600:
                    raise Halt("limit", "Usage limit still hit after waiting "
                                        f"{self.args.max_wait_hours}h in total. Run again later.")
                self.log(f"usage or rate limit hit; waiting about {secs / 60:.0f} min, then retrying this step")
                self.sleep(secs)
                continue
            if res.status in ("transient", "timeout"):
                transient += 1
                if transient > 3:
                    return res
                wait = (60, 300, 900)[transient - 1]
                self.log(f"{res.status}; retry {transient}/3 in {wait // 60} min")
                self.sleep(wait)
                continue
            return res

    # ---- prompts
    def decisions_text(self):
        p = self.ws / "PROGRESS.md"
        if not p.exists():
            return "(none)"
        lines, grab = [], False
        for line in p.read_text().splitlines():
            if line.startswith("## "):
                grab = line.lower().startswith("## decisions")
                continue
            if grab:
                lines.append(line)
        txt = "\n".join(lines).strip()
        return txt[-6000:] if txt else "(none)"

    def spec_pack(self, s):
        toks, seen, parts = list(s.get("features", [])) + list(s.get("spec_refs", [])), set(), []
        for t in toks:
            if t in seen:
                continue
            seen.add(t)
            parts.append(self.sections.get(t, f"(spec section {t} not found)"))
        text = "\n\n".join(parts)
        if len(text) > 120000:
            self.log(f"{s['id']}: spec excerpt is {len(text) // 4} tokens; truncated to about 30,000")
            text = text[:120000] + "\n\n(truncated)"
        return text

    def header(self, s, st):
        gate = "\n".join(f"  - {c}" for c in s.get("gate", []))
        answer = f"\nOWNER ANSWER FOR THIS SLICE:\n{st['answer']}\n" if st.get("answer") else ""
        notes = f"\nSLICE NOTES:\n{s['notes']}\n" if s.get("notes") else ""
        repo = "the project root" if s["repo"] == "." else s["repo"]
        return (
            "RUNNER MODE: you are one step in an unattended pipeline. Nobody can answer questions.\n"
            f"Slice {s['id']}: {s.get('title', '')}\n"
            f"Repo: {repo} (your working directory). Features: {', '.join(s.get('features', []))}.\n"
            "Rules for this run:\n"
            "- The spec excerpts you need are included below. Do not read SPEC.md, PLAN.md or PROGRESS.md.\n"
            "- If you cannot continue because the spec is silent, ambiguous or contradictory, or a decision "
            "from the owner is required, make no further changes and end your final reply with one line: "
            "NEEDS_INPUT: <the question and the options you see>.\n"
            "- Do not run git commands that change state (add, commit, stash, switch, reset, push). The runner does git.\n"
            f"- The runner runs these gate commands itself after your step:\n{gate}\n"
            "  You may run a gate command yourself if it takes under a minute; leave slow ones to the runner.\n"
            f"{notes}{answer}\n=== SPEC EXCERPTS ===\n{self.spec_pack(s)}\n\n"
            f"=== OWNER DECISIONS SO FAR ===\n{self.decisions_text()}\n=== END ===\n")

    def tester_prompt(self, s, st):
        return (self.header(s, st) + "\nTASK: write the failing tests for this slice from the Acceptance criteria "
                "of the features above, as your instructions describe. Do not write production code except "
                "the minimal stubs your instructions allow. Reply with your short report.")

    def builder_prompt(self, s, st, feedback):
        if feedback:
            task = ("TASK: the previous attempt did not pass. Fix the cause, without weakening tests or "
                    f"loosening checks.\nFEEDBACK:\n{feedback}\n")
        else:
            task = "TASK: implement this slice so its tests pass, as your instructions describe.\n"
        return self.header(s, st) + "\n" + task + "Reply with your short report."

    def reviewer_prompt(self, s, st, gate_report):
        return (self.header(s, st) + "\nTASK: review this slice as your instructions describe. The runner already "
                "ran the gate, so do not run it again; its result is below. Use read-only git commands to see "
                "the diff. Your first line must be PASS or FAIL.\n"
                f"GATE RESULT:\n{gate_report}\n")

    # ---- gate, scope, secrets
    def run_gate(self, s, repo):
        report, ok = [], True
        for c in s.get("gate", []):
            if DANGEROUS_GATE_RE.search(c):
                raise Halt("config", f"Refusing to run dangerous gate command: {c}")
            self.log(f"{s['id']}: gate: {c}")
            try:
                p = subprocess.run(c, shell=True, cwd=str(repo), capture_output=True, text=True,
                                   timeout=self.args.gate_timeout_min * 60, env=self.child_env())
                out = (p.stdout + p.stderr).strip().splitlines()[-40:]
                code = p.returncode
            except subprocess.TimeoutExpired:
                out, code = ["(timed out)"], 124
            report.append(f"$ {c}\nexit {code}\n" + "\n".join(out))
            if code != 0:
                ok = False
                break
        return ok, "\n\n".join(report)

    def scope_problems(self, s, repo):
        pats = s.get("paths")
        if not pats:
            return []
        return [p for _, p in status_entries(repo) if not any(path_matches(p, pat) for pat in pats)]

    def secret_problems(self, repo):
        if self.args.no_secret_scan:
            return []
        found = []
        for _, p in status_entries(repo):
            f = Path(repo) / p
            if not f.is_file() or f.stat().st_size > 1_000_000:
                continue
            text = f.read_text(errors="ignore")
            for name, rx in SECRET_PATTERNS:
                if rx.search(text):
                    found.append(f"{p}: looks like a {name}")
        return found

    # ---- repo preparation
    def stash(self, repo, label):
        if not status_entries(repo):
            return None
        git(repo, "stash", "push", "-u", "-m", label)
        return git(repo, "stash", "list", "-1").stdout.strip()

    def prepare_repo(self, repo, s, st, was_running):
        if status_entries(repo):
            if was_running:
                ref = self.stash(repo, f"autorun-interrupted-{s['id']}")
                self.log(f"{s['id']}: stashed leftovers of an interrupted attempt: {ref}")
                st["tester_done"] = False
            else:
                raise Halt("dirty", f"{s['repo']} has uncommitted changes. Commit or stash them, then run again "
                                    "(the runner never touches your own work).")
        cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if cur != self.branch:
            exists = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{self.branch}", check=False).returncode == 0
            git(repo, "switch", self.branch) if exists else git(repo, "switch", "-c", self.branch)
            self.log(f"{s['repo']}: working on branch {self.branch}")

    # ---- progress file and reports
    def progress_add(self, section, line):
        p = self.ws / "PROGRESS.md"
        lines = p.read_text().splitlines() if p.exists() else ["# PROGRESS"]
        idx = next((i for i, l in enumerate(lines) if l.lower().startswith("## " + section.lower())), None)
        if idx is None:
            lines += ["", f"## {section}", line]
        else:
            end = next((j for j in range(idx + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
            while end > idx + 1 and not lines[end - 1].strip():
                end -= 1
            lines.insert(end, line)
        p.write_text("\n".join(lines) + "\n")

    def write_reports(self, halt=None):
        out = [f"# Autorun report: {self.plan['milestone']}", f"Written {now()}.", ""]
        if halt:
            out += [f"**Stopped: {halt.kind}.** {halt.message}", ""]
        out += [f"Estimated cost across all runs (client-side API-rate estimate, not plan usage): "
                f"${self.state.get('cost', 0.0):.2f}", "",
                "| Slice | Status | Rounds | Notes |", "|---|---|---|---|"]
        inbox = []
        for sid in self.order:
            st, s = self.st(sid), self.slices[sid]
            note = ""
            if st["status"] == "done":
                note = f"commit {st.get('commit', '')}"
            elif st["status"] == "blocked":
                note = "needs your answer, see INBOX.md"
                inbox.append(f"## {sid}: {s.get('title', '')}\n\n{st.get('question', '')}\n\n"
                             f"Answer by writing a file: `autorun/answers/{sid}.md`, then run the runner again.\n")
            elif st["status"] == "failed":
                note = (st.get("reason", "") + f" {st.get('stash') or ''}").strip()
            elif st["status"] == "pending" and s.get("wait_for"):
                missing = [w for w in s["wait_for"] if not (self.ws / w).exists()]
                if missing:
                    note = "waiting for: " + ", ".join(missing)
            out.append(f"| {sid} | {st['status']} | {st.get('rounds', 0)} | {note} |")
        out += ["", "Logs: `autorun/logs/<slice>/`. Failed or blocked work is kept in `git stash list` of the repo.",
                f"Review the work with `git log {self.branch}` in each repo."]
        (self.auto / "REPORT.md").write_text("\n".join(out) + "\n")
        (self.auto / "INBOX.md").write_text("# Questions waiting for you\n\n" + ("\n".join(inbox) if inbox else "(none)\n"))

    def notify(self, title, message):
        message = message.replace("\n", " ")[:300]
        self.log(f"NOTIFY: {title}: {message}")
        cmd = self.args.notify_cmd or os.environ.get("AUTORUN_NOTIFY_CMD")
        topic = os.environ.get("AUTORUN_NTFY_TOPIC")
        try:
            if cmd:
                subprocess.run(cmd, shell=True, input=f"{title}: {message}", text=True, timeout=30)
            if topic and shutil.which("curl"):
                subprocess.run(["curl", "-s", "-m", "15", "-H", f"Title: {title}", "-d", message,
                                f"https://ntfy.sh/{topic}"], capture_output=True, timeout=30)
            if os.environ.get("AUTORUN_NO_DESKTOP_NOTIFY"):
                return
            if sys.platform == "darwin" and shutil.which("osascript"):
                safe = message.replace('"', "'")
                subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "{title}" sound name "Glass"'],
                               capture_output=True, timeout=15)
            elif shutil.which("notify-send"):
                subprocess.run(["notify-send", title, message], capture_output=True, timeout=15)
        except Exception as e:  # notifications must never crash the runner
            self.log(f"notification failed: {e}")

    # ---- slice life cycle
    def block(self, s, repo, question):
        st = self.st(s["id"])
        st.update(status="blocked", question=question, blocked_ts=time.time())
        st["stash"] = self.stash(repo, f"autorun-blocked-{s['id']}")
        self.log(f"{s['id']}: BLOCKED, needs input: {question[:200]}")
        self.save_state()

    def fail(self, s, repo, reason):
        st = self.st(s["id"])
        st.update(status="failed", reason=reason)
        st["stash"] = self.stash(repo, f"autorun-failed-{s['id']}")
        self.log(f"{s['id']}: FAILED: {reason[:300]}")
        self.save_state()

    def commit(self, s, repo, st):
        msg = f"{', '.join(s.get('features', []))}: {s.get('title', s['id'])}\n\nautorun slice {s['id']}"
        git(repo, "add", "-A")
        p = git(repo, "-c", "commit.gpgsign=false", "commit", "-m", msg, check=False)
        if p.returncode != 0:
            return None, (p.stdout + p.stderr).strip()[-500:]
        return git(repo, "rev-parse", "--short", "HEAD").stdout.strip(), ""

    def run_slice(self, s):
        sid = s["id"]
        st = self.st(sid)
        repo = self.ws / s["repo"]
        was_running = st["status"] == "running"
        st.update(status="running", started_at=now(), rounds=0)
        self.save_state()
        self.prepare_repo(repo, s, st, was_running)
        if s.get("tester", True) and not st.get("tester_done"):
            r = self.run_step("tester", s, self.tester_prompt(s, st), "tests", repo)
            if r.needs_input:
                return self.block(s, repo, r.needs_input)
            if not r.usable:
                return self.fail(s, repo, f"tester step ended with status {r.status}")
            st["tester_done"] = True
            self.save_state()
        feedback = None
        for rnd in range(self.args.fix_rounds + 1):
            st["rounds"] = rnd + 1
            r = self.run_step("builder", s, self.builder_prompt(s, st, feedback), f"build{rnd + 1}", repo)
            if r.needs_input:
                return self.block(s, repo, r.needs_input)
            if not r.usable:
                feedback = f"The builder step ended with status {r.status}. Continue the work from the current files."
                continue
            ok, gate_report = self.run_gate(s, repo)
            problems = []
            if not ok:
                problems.append("The gate failed:\n" + gate_report)
            scope = self.scope_problems(s, repo)
            if scope:
                problems.append("Files outside this slice's allowed paths were changed; revert them: "
                                + ", ".join(scope[:20]))
            secrets = self.secret_problems(repo)
            if secrets:
                problems.append("Possible secrets in the changes; remove them: " + "; ".join(secrets))
            if not status_entries(repo):
                problems.append("The step produced no file changes.")
            if problems:
                feedback = "\n\n".join(problems)
                self.log(f"{sid}: checks failed in round {rnd + 1}")
                continue
            fp = fingerprint(repo)
            rv = self.run_step("reviewer", s, self.reviewer_prompt(s, st, gate_report), f"review{rnd + 1}", repo)
            if fingerprint(repo) != fp:
                self.fail(s, repo, "reviewer modified files")
                raise Halt("safety", f"{sid}: the reviewer changed files in {s['repo']}. Work was stashed. "
                                     "Check autorun/logs before continuing.")
            if rv.needs_input:
                return self.block(s, repo, rv.needs_input)
            first = next((l.strip() for l in (rv.text or "").splitlines() if l.strip()), "")
            if rv.usable and first.upper().startswith("PASS"):
                sha, err = self.commit(s, repo, st)
                if not sha:
                    feedback = "The commit failed (a git hook?):\n" + err
                    continue
                st.update(status="done", commit=sha, finished_at=now())
                self.progress_add("Done", f"- {dt.date.today()} {sid} done: {s.get('title', '')} "
                                          f"({s['repo']} {sha}, {st['rounds']} round(s))")
                self.slices_run += 1
                self.log(f"{sid}: DONE, committed {sha} on {self.branch}")
                self.save_state()
                return
            feedback = "The independent review said:\n" + (rv.text or f"(no verdict, status {rv.status})")[:4000]
        self.fail(s, repo, f"not accepted after {self.args.fix_rounds + 1} builder round(s)")

    # ---- scheduling
    def ingest_answers(self):
        for sid in self.order:
            st = self.st(sid)
            f = self.auto / "answers" / f"{sid}.md"
            if st["status"] == "blocked" and f.exists() and f.stat().st_mtime > st.get("blocked_ts", 0):
                st.update(status="pending", answer=f.read_text().strip(), question=None, tester_done=False)
                one = " ".join(st["answer"].split())[:300]
                self.progress_add("Decisions and answered questions", f"- {dt.date.today()} {sid}: {one}")
                self.log(f"{sid}: answer found, slice is pending again")
        self.save_state()

    def runnable(self):
        for sid in self.order:
            s, st = self.slices[sid], self.st(sid)
            if st["status"] not in ("pending", "running"):
                continue
            if any(self.st(d)["status"] != "done" for d in s.get("depends_on", [])):
                continue
            if any(not (self.ws / w).exists() for w in s.get("wait_for", [])):
                continue
            return s
        return None

    def complete_human_slices(self):
        for sid in self.order:
            s, st = self.slices[sid], self.st(sid)
            if s.get("kind") == "human" and st["status"] == "pending" \
                    and all(self.st(d)["status"] == "done" for d in s.get("depends_on", [])) \
                    and all((self.ws / w).exists() for w in s.get("wait_for", [])):
                st.update(status="done", finished_at=now())
                self.progress_add("Done", f"- {dt.date.today()} {sid} signed off by owner: {s.get('title', '')}")
                self.log(f"{sid}: human sign-off found, marked done")
        self.save_state()

    def milestone_gate(self):
        results = []
        for repo, cmds in (self.plan.get("milestone_gate") or {}).items():
            for c in cmds:
                if DANGEROUS_GATE_RE.search(c):
                    results.append((repo, c, 1, "refused: dangerous command"))
                    continue
                p = subprocess.run(c, shell=True, cwd=str(self.ws / repo), capture_output=True, text=True,
                                   timeout=self.args.gate_timeout_min * 60, env=self.child_env())
                results.append((repo, c, p.returncode, (p.stdout + p.stderr).strip()[-300:]))
        return results

    # ---- environment checks
    def check_environment(self):
        errors, warnings = [], []
        for n in ("CLAUDE.md", "SPEC.md", "PROGRESS.md"):
            if not (self.ws / n).exists():
                errors.append(f"{n} is missing in {self.ws}")
        for r in ROLES:
            p = self.ws / ".claude" / "agents" / f"{r}.md"
            if not p.exists():
                errors.append(f"subagent file .claude/agents/{r}.md is missing in {self.ws}")
                continue
            try:
                parse_agent(p.read_text())
            except ValueError as e:
                errors.append(f".claude/agents/{r}.md: {e}")
        if not shutil.which(self.claude):
            errors.append(f"`{self.claude}` not found on PATH")
        else:
            v = subprocess.run([self.claude, "--version"], capture_output=True, text=True).stdout
            m = re.search(r"(\d+)\.(\d+)\.(\d+)", v)
            if m and tuple(int(x) for x in m.groups()) < MIN_CLAUDE:
                errors.append(f"Claude Code {m.group(0)} is too old; need {'.'.join(map(str, MIN_CLAUDE))} or newer (run `claude update`)")
        if not self.settings.exists():
            warnings.append("autorun/settings.json is missing: no allow or deny rules will be passed to Claude Code")
        if "ANTHROPIC_API_KEY" in os.environ and not self.args.allow_api_key:
            warnings.append("ANTHROPIC_API_KEY is set; the runner removes it so your plan login is used")
        if self.single:
            added = ensure_excluded(self.ws)
            if added:
                warnings.append("added the workflow files to .git/info/exclude: " + " ".join(added))
            tracked = git(self.ws, "ls-files", "--", *RUNNER_WRITES).stdout.split()
            if tracked:
                errors.append("these files are tracked by git but the runner writes them during a run: "
                              + ", ".join(tracked) + f". Untrack them: git rm -r --cached {' '.join(RUNNER_WRITES)}")
        e, w = validate_plan(self.plan, self.ws, self.sections)
        for r in self.repos:
            if (self.ws / r / ".git").exists() and git(self.ws / r, "rev-parse", "--verify", "--quiet", "HEAD",
                                                         check=False).returncode != 0:
                e.append(f"repo '{r}' has no commits yet. Make one first: git commit --allow-empty -m 'Initial commit'")
        return errors + e, warnings + w

    def preflight(self):
        repo = next((self.ws / self.slices[s]["repo"] for s in self.order if self.slices[s].get("repo")), self.ws)
        first = next((l.strip().lstrip("# ").strip() for l in (self.ws / "CLAUDE.md").read_text().splitlines() if l.strip()), "")
        prompt = ("Preflight check. Do not use any tools. Reply with exactly two lines. Line 1: the first line of "
                  "the project's CLAUDE.md in your context (the one in your working folder or a folder above it, "
                  "not your user-level instructions), or NONE. Line 2: READY")
        s = {"id": "preflight"}
        r = self.run_step("tester", s, prompt, "canary", repo, max_turns=4, record=False)
        if not r.usable:
            raise Halt("preflight", f"The test call failed with status {r.status}: {r.blob[-400:]}")
        if first.lower() not in r.text.lower():
            raise Halt("preflight", "Claude did not see this project's CLAUDE.md in headless mode. Headless runs "
                                    "skip it in folders Claude Code does not trust yet: run `claude` once in "
                                    f"{self.ws}, accept the trust prompt, quit, and start the runner again. If that "
                                    "does not help, your version may run -p in bare mode (docs/how-it-works.md).")
        mode = r.init.get("permissionMode")
        if mode and mode != self.args.mode:
            raise Halt("preflight", f"Claude Code started in permission mode '{mode}', not '{self.args.mode}'. "
                                    "Auto mode may be off for your account or organization; "
                                    "try --mode acceptEdits (see docs/how-it-works.md).")
        source = r.init.get("apiKeySource")
        if source not in (None, "none") and not self.args.allow_api_key:
            raise Halt("preflight", f"Claude Code is using an API key ({source}), which is billed through the API, "
                                    "not your plan. Remove it, or pass --allow-api-key if that is what you want.")
        self.log(f"preflight OK: Claude Code {r.init.get('claude_code_version', '?')}, mode {self.args.mode}, "
                 "login, agent and CLAUDE.md all work")

    # ---- main
    def run(self):
        if not self.take_lock():
            print(f"Another runner is already working in {self.ws} (autorun/LOCK). "
                  "Wait for it, or create autorun/STOP to stop it after its current step.", flush=True)
            return 1
        try:
            return self._run()
        finally:
            self.release_lock()

    def _run(self):
        self.load_state()
        for sid in self.args.retry or []:
            if sid in self.state["slices"]:
                self.state["slices"][sid].update(status="pending", tester_done=False, question=None)
        halt = None
        try:
            errors, warnings = self.check_environment()
            for w in warnings:
                self.log("warning: " + w)
            if errors:
                raise Halt("config", "\n".join(errors))
            if self.args.dry_run:
                self.dry_run()
                return 0
            if not self.args.skip_preflight:
                self.preflight()
            while True:
                self.check_stop()
                self.ingest_answers()
                self.complete_human_slices()
                if self.args.only:
                    cand = self.slices[self.args.only]
                    s = cand if self.st(cand["id"])["status"] in ("pending", "running") else None
                else:
                    s = self.runnable()
                if s is None or s.get("kind") == "human":
                    break
                self.check_limits()
                self.run_slice(s)
                if self.args.only:
                    break
            pending = [x for x in self.order if self.st(x)["status"] in ("pending", "running")]
            blocked = [x for x in self.order if self.st(x)["status"] == "blocked"]
            failed = [x for x in self.order if self.st(x)["status"] == "failed"]
            if not (pending or blocked or failed):
                gates = self.milestone_gate()
                bad = [g for g in gates if g[2] != 0]
                if bad:
                    raise Halt("milestone-gate", "All slices done but the milestone gate failed: "
                               + "; ".join(f"{g[0]}: {g[1]} (exit {g[2]})" for g in bad))
                self.state["complete"] = True
                self.progress_add("Done", f"- {dt.date.today()} milestone {self.plan['milestone']} complete: "
                                          f"milestone gate passed; branch {self.branch}")
                raise Halt("complete", f"Milestone {self.plan['milestone']} is complete. Review the branch "
                                       f"{self.branch} in each repo.")
            if self.args.only and self.st(self.args.only)["status"] == "done":
                raise Halt("slices", f"Slice {self.args.only} is done (--only). Review it, then run without --only.")
            waiting = [x for x in pending if any(not (self.ws / w).exists() for w in self.slices[x].get("wait_for", []))]
            parts = []
            if blocked:
                parts.append(f"{len(blocked)} slice(s) need your answer (autorun/INBOX.md): {', '.join(blocked)}")
            if failed:
                parts.append(f"{len(failed)} failed: {', '.join(failed)}")
            if waiting:
                parts.append("waiting for your sign-off files: " + "; ".join(
                    w for x in waiting for w in self.slices[x].get("wait_for", []) if not (self.ws / w).exists()))
            if pending and not waiting and not blocked and not failed:
                parts.append("slices left but none runnable: " + ", ".join(pending))
            raise Halt("needs-you" if (blocked or waiting) else "stuck", "; ".join(parts) or "nothing left to run")
        except Halt as h:
            halt = h
        except KeyboardInterrupt:
            halt = Halt("interrupted", "Interrupted with Ctrl+C. State is saved; run again to continue.")
        self.save_state()
        self.write_reports(halt)
        self.log(f"STOPPED ({halt.kind}): {halt.message}")
        if halt.kind != "config":
            self.notify(f"autorun {self.plan['milestone']}: {halt.kind}", halt.message)
        return 0 if halt.kind in ("complete", "needs-you", "stopped", "time", "budget", "slices", "interrupted") else 1

    def dry_run(self):
        print(f"Milestone {self.plan['milestone']}, branch {self.branch}, mode {self.args.mode}, "
              f"layout {'single repo' if self.single else 'workspace'}")
        for sid in self.order:
            s = self.slices[sid]
            print(f"- {sid} [{self.st(sid)['status']}] {s.get('title', '')} "
                  f"({s.get('kind', 'build')}, repo {s.get('repo', '-')}, deps {s.get('depends_on', [])}, "
                  f"wait_for {s.get('wait_for', [])})")
            for c in s.get("gate", []):
                print(f"    gate: {c}")
        cmd = self.build_cmd("builder", "<prompt>")
        cmd[cmd.index("--agents") + 1] = "<builder agent json>"
        print("Example step command:", " ".join(cmd))


def main():
    ap = argparse.ArgumentParser(description="Unattended slice runner: runs one milestone from plan.json, "
                                             "one slice at a time, with a fresh `claude -p` per step.")
    ap.add_argument("--workspace", default=os.getcwd(),
                    help="project root holding SPEC.md and plan.json (default: current folder)")
    ap.add_argument("--plan", help="path to plan.json (default: <workspace>/plan.json)")
    ap.add_argument("--mode", default="auto", choices=["auto", "acceptEdits"],
                    help="Claude Code permission mode for every step (default: auto)")
    ap.add_argument("--check", action="store_true", help="validate environment and plan, then exit (no model calls)")
    ap.add_argument("--dry-run", action="store_true", help="print what would run, then exit")
    ap.add_argument("--skip-preflight", action="store_true", help="skip the small test call before the run")
    ap.add_argument("--only", help="run just this slice id, then stop")
    ap.add_argument("--retry", nargs="*", help="slice ids to reset to pending (failed or blocked)")
    ap.add_argument("--fix-rounds", type=int, default=2, help="extra builder rounds after a failure (default 2)")
    ap.add_argument("--max-hours", type=float, default=10, help="stop starting new steps after this many hours")
    ap.add_argument("--max-wait-hours", type=float, default=6, help="total time to wait on usage limits")
    ap.add_argument("--max-slices", type=int, default=0, help="stop after this many slices (0 = no limit)")
    ap.add_argument("--budget-usd", type=float, default=0,
                    help="soft cap on the estimated API-rate cost of this run (0 = none)")
    ap.add_argument("--gate-timeout-min", type=int, default=30)
    ap.add_argument("--builder-model"), ap.add_argument("--reviewer-model"), ap.add_argument("--tester-model")
    ap.add_argument("--allow-api-key", action="store_true", help="keep ANTHROPIC_API_KEY (API billing!)")
    ap.add_argument("--no-secret-scan", action="store_true")
    ap.add_argument("--notify-cmd", help="shell command that receives the message on stdin")
    ap.add_argument("--claude-bin", help=argparse.SUPPRESS)
    args = ap.parse_args()
    plan = Path(args.plan) if args.plan else Path(args.workspace) / "plan.json"
    if not plan.exists():
        print(f"{plan} not found. Run /afk-build:start in Claude Code to plan a milestone.")
        return 1
    runner = Runner(args)
    if args.only and args.only not in runner.slices:
        print(f"Unknown slice id for --only: {args.only}")
        return 1
    if args.check:
        errors, warnings = runner.check_environment()
        for w in warnings:
            print("warning:", w)
        for e in errors:
            print("ERROR:", e)
        print("OK" if not errors else f"{len(errors)} error(s)")
        return 1 if errors else 0
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    return runner.run()


if __name__ == "__main__":
    sys.exit(main())
