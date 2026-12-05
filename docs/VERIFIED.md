# Verified with the real Claude Code

Date: 2026-12-05. Claude Code 2.1.337 on macOS (Apple silicon), with a Claude plan login. The mock test suite
(`tests/run_tests.py`) passed on Python 3.8.20, 3.9.10 and 3.13.3. The probes used haiku and cost a few cents in total.

## (a) Where subagent files must live

| Setup | Result |
|---|---|
| Agent in `<workspace>/.claude/agents/`, Claude started in `<workspace>/<repo>` (the workspace is not a git repo) | `--agent 'x' not found`, exit 1, before any model call |
| Agent in `<workspace>/<repo>/.claude/agents/` | found; init shows the agent's tools and model (`claude-haiku-5-5`) |
| Agent passed with `--agents <file or JSON>` | found; `tools`, `model`, `disallowedTools` and `maxTurns` accepted |
| Agent in `<workspace>/.claude/agents/`, Claude started in the workspace folder itself | found |

Decision: the scaffold puts the agents in `<project root>/.claude/agents/`. The runner reads the step's agent file and
passes it inline with `--agents`, which works in both layouts and outranks a same-named agent in `~/.claude/agents`.
Plugin-bundled agents are not used.

Also seen: an agent whose `tools` include Bash gets no separate Grep and Glob tools (init lists `Read, Edit, Write, Bash`);
an agent without Bash gets `Read, Grep, Glob`. The Explore template therefore stays read-only without Bash.

## (b) Preflight: login, permission mode, CLAUDE.md

- Login: init reports `apiKeySource: "none"` (plan login). The runner removes `ANTHROPIC_API_KEY`, and the preflight halts if any other API key source shows up.
- `--bare` is not the default for `-p` in 2.1.337: CLAUDE.md is loaded without extra flags.
- **Found:** headless runs load the project's `CLAUDE.md` only in a folder Claude Code trusts (trust dialog accepted), or a subfolder of one. In an untrusted folder, `-p` runs without it and says nothing. Three probes: untrusted folder, CLAUDE.md untracked → not loaded; same, git-ignored → not loaded; subfolder of a trusted folder → loaded. The preflight caught this in the first real run, and its message now names the fix (open `claude` once in the folder and accept the trust prompt).
- **Found:** with a user-level `~/.claude/CLAUDE.md` present, the original canary question ("first line of the project instructions") was answered with the user-level file. It now asks for the project's own CLAUDE.md, which returned the right line.

## (c) Permission modes

- `--permission-mode auto` works on this account: init reports `permissionMode: "auto"` and every step ran. The preflight halts if init reports another mode.
- `--permission-mode acceptEdits --permission-prompts none`, in a haiku probe that writes a file and runs `python3 -c "print(6*7)"`:
  - With no allow rule, the Write succeeded. The Bash call was denied; `permission_denials` lists it, the model was told nobody can approve it, and the run went on (exit 0).
  - With `"allow": ["Bash(python3 -c *)"]` in `--settings`, both succeeded.
  - So the fallback works only if `autorun/settings.json` allows the commands the agents need.

## (d) Usage-limit wording (not triggered on purpose)

- From anthropics/claude-code issues: `You've hit your 5-hour limit · resets 1am (America/Santiago)` (#112934, 2026-11-29), `You've hit your weekly limit · resets 11am (UTC)` (#103820, 2026-10-20), `You've hit your session limit · resets 3:50pm (Asia/Tokyo)` (#86272, 2026-08-13). The older form `Claude AI usage limit reached|<epoch>` appears in 2025 issues (#11429).
- #103820 reports that in `-p --output-format stream-json` the limit text can miss stdout, while the last `rate_limit_event` carries `resetsAt`. Every real stream seen here held `{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": <epoch>, "rateLimitType": "five_hour", ...}}`; #104690 shows `"status": "rejected"`.
- The runner therefore takes the reset time from a non-allowed `rate_limit_event` first and falls back to the text. Parsing `(UTC)` as a time zone was a bug, fixed and tested.
- These event fields are not in the documentation, so they may change.

## (e) examples/hello-cli, end to end

A fresh copy went into a trusted folder, then `afk.py scaffold`, `./afk --check` (OK) and `./afk --only M0-1`, with the default models:

| Step | Model | Result | Turns | Estimated cost |
|---|---|---|---|---|
| preflight | sonnet | ok: Claude Code 2.1.337, mode auto, plan login, project CLAUDE.md seen | 1 | $0.04 |
| tester | sonnet | 8 tests in `tests/test_hello.py`, named `test_F01_A1_...` | 3 | $0.09 |
| builder | sonnet | `hello.py`; gate `python3 -m unittest discover -s tests -q` passed | 4 | $0.07 |
| reviewer | opus | PASS, with every criterion cited by test and line, and one non-blocking note | 4 | $0.16 |

- The runner committed `F-01: Greet a name` to `autorun/M0`, holding only `hello.py` and `tests/test_hello.py`. It added the PROGRESS line, and git status was clean afterwards.
- The whole run took 1 minute 18 seconds. The costs are Claude Code's client-side estimates; the usage came from the plan.
- `afk.py status` then reported "1 of 2 slices done", with `./afk` to continue.

## Plugin and skill

- `claude plugin validate .` and `--strict`: passed. One plugin-directory note: no listing icon.
- `claude plugin marketplace add .` is rejected ("Invalid marketplace source format. Try: owner/repo, https://..., or ./path"); `claude plugin marketplace add ./` works. Then `claude plugin install afk-build@afk-build` installed 0.1.0 at user scope.
- `/afk-build:start` headless (`-p`, sonnet) in an empty folder: the status injection ran, and the interview asked batch 1 with defaults ($0.18).
  - **Found** on the first try: reading the step guide in the skill folder was denied, because it lies outside the session's working folder.
  - Fixed: `afk.py status --guide` prints the current step's guide and template through the skill's one allowed Bash rule, so no file outside the project needs a Read.
- `/afk-build:start` headless (sonnet, acceptEdits) in a fresh hello-cli copy: it ran the scaffold step and reviewed CLAUDE.md and the settings. 7 turns, $0.23, no permission denials, git status clean afterwards. It ended with the supervised and overnight commands and did not start the runner.

## Not verified

- Real runs on Linux (CI runs only the mock suite there). Windows and WSL are not supported.
- A live usage-limit hit and the wait that follows.
- Auto mode turned off by an admin; the preflight should catch it.
- The planned switch of `claude -p` to bare mode.
- Installing from GitHub (`shipafk/afk-build` is not published yet), and the GitHub Actions workflow (it runs once the repo is pushed).
