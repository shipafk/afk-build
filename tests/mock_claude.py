#!/usr/bin/env python3
"""
Fake `claude` for the afk-build tests. Standard library only.

It answers `--version`, and for `-p` it prints stream-json lines the way Claude Code
does (init, rate_limit_event, result). What each call does comes from a scenario
file named by MOCK_SCENARIO:

  {"builder": [ {step for call 1}, {step for call 2}, ... ], "reviewer": {one step for every call}}

Keys are agent names, or "preflight" for the runner's canary call. A list is used in
order and its last entry repeats. Step fields (all optional):
  write {path: text}   delete [paths]   shell [commands]   sleep seconds
  text  subtype  is_error  exit  stderr  no_result  cost  turns  init {field: value}
  rate_limit {"status": "rejected", "resets_in": seconds, "type": "five_hour"}
  echo_claude_md (preflight only, default true)
Every call is appended to MOCK_LOG as one JSON line.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULTS = {
    "tester": {"write": {"tests/test_feature.txt": "test {n}\n"}, "text": "Tests written; 1 fails as expected."},
    "builder": {"write": {"src/app.txt": "built {n}\n"}, "text": "Implemented; gate passes."},
    "reviewer": {"text": "PASS\nAll criteria covered."},
    "preflight": {"echo_claude_md": True},
}


def arg(name, default=None):
    a = sys.argv
    if name in a and a.index(name) + 1 < len(a):
        return a[a.index(name) + 1]
    return default


def claude_md_first_line():
    d = Path.cwd()
    for p in [d] + list(d.parents):
        f = p / "CLAUDE.md"
        if f.exists():
            return next((l.strip() for l in f.read_text().splitlines() if l.strip()), "")
    return "NONE"


def emit(obj):
    print(json.dumps(obj), flush=True)


def main():
    if "--version" in sys.argv:
        print(os.environ.get("MOCK_VERSION", "2.1.337") + " (Claude Code)")
        return 0
    prompt = arg("-p", "")
    role = arg("--agent", "none")
    agents = json.loads(arg("--agents", "{}"))
    if role not in agents:
        sys.stderr.write(f"--agent '{role}' not found.\n")
        return 1
    key = "preflight" if prompt.startswith("Preflight check") else role
    scen_path = os.environ.get("MOCK_SCENARIO")
    scen = json.loads(Path(scen_path).read_text()) if scen_path and Path(scen_path).exists() else {}
    counts_path = Path(scen_path + ".counts") if scen_path else None
    counts = json.loads(counts_path.read_text()) if counts_path and counts_path.exists() else {}
    n = counts.get(key, 0)
    counts[key] = n + 1
    if counts_path:
        counts_path.write_text(json.dumps(counts))
    steps = scen.get(key, DEFAULTS.get(key, {}))
    step = steps if isinstance(steps, dict) else (steps[min(n, len(steps) - 1)] if steps else {})
    if os.environ.get("MOCK_LOG"):
        with open(os.environ["MOCK_LOG"], "a") as f:
            f.write(json.dumps({"key": key, "n": n, "cwd": os.getcwd(), "argv": sys.argv[1:],
                                "api_key": "ANTHROPIC_API_KEY" in os.environ, "prompt": prompt}) + "\n")

    for rel, text in (step.get("write") or {}).items():
        p = Path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text.replace("{n}", str(n)))
    for rel in step.get("delete") or []:
        if Path(rel).exists():
            Path(rel).unlink()
    for cmd in step.get("shell") or []:
        subprocess.run(cmd, shell=True, capture_output=True)
    time.sleep(step.get("sleep", 0))

    init = {"type": "system", "subtype": "init", "cwd": os.getcwd(), "session_id": "mock",
            "tools": agents[role].get("tools", []), "model": agents[role].get("model", arg("--model")),
            "permissionMode": arg("--permission-mode", "default"),
            "apiKeySource": "ANTHROPIC_API_KEY" if "ANTHROPIC_API_KEY" in os.environ else "none",
            "claude_code_version": os.environ.get("MOCK_VERSION", "2.1.337")}
    init.update(step.get("init") or {})
    emit(init)
    rl = step.get("rate_limit") or {"status": "allowed", "resets_in": 3600}
    emit({"type": "rate_limit_event", "rate_limit_info": {
        "status": rl["status"], "resetsAt": int(time.time() + rl.get("resets_in", 3600)),
        "rateLimitType": rl.get("type", "five_hour")}})
    if step.get("stderr"):
        sys.stderr.write(step["stderr"] + "\n")
    text = step.get("text", "")
    if key == "preflight" and step.get("echo_claude_md", True):
        text = claude_md_first_line() + "\nREADY"
    if not step.get("no_result"):
        emit({"type": "result", "subtype": step.get("subtype", "success"), "is_error": step.get("is_error", False),
              "num_turns": step.get("turns", 3), "total_cost_usd": step.get("cost", 0.01), "result": text,
              "permission_denials": []})
    return step.get("exit", 0)


if __name__ == "__main__":
    sys.exit(main())
