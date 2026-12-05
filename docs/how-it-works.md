# How afk-build works

## The four steps

`/afk-build:start` runs `scripts/afk.py status`, which reads the project folder and names one step:

| Status | What happens |
|---|---|
| `interview` | Claude asks in five short batches (scope; stack and repos; milestones and gates; never-rules and stop-and-ask; open questions), each with offered defaults. Then it writes `SPEC.md`. |
| `scaffold` | `afk.py scaffold` creates the project files (below). Then Claude reviews `CLAUDE.md` and the settings with you. |
| `plan` | In plan mode, Claude plans the next milestone. You approve it; it writes `PLAN.md` and `plan.json` and runs `./afk --check`. |
| `ready`, `running`, `needs-you`, `failed`, `gate` | Claude shows the exact command to run, the questions waiting in `autorun/INBOX.md`, or how to retry. |

## Files in your project

| File | Written by | Purpose |
|---|---|---|
| `SPEC.md` | interview | The product. Headings carry stable tokens (`3.3`, `F-17`, `9`); the runner cuts excerpts by them. |
| `CLAUDE.md` | scaffold | Rules every session loads: workflow, Definition of done, Never list, stop-and-ask list. |
| `PROGRESS.md` | you, Claude, runner | The handoff: current milestone, done slices, answered questions, manual checks owed. |
| `PLAN.md`, `plan.json` | plan step | One milestone: the human-readable plan and the runner's machine-readable copy. |
| `.claude/agents/` | scaffold | `tester`, `builder`, `reviewer` (read-only) and `Explore` (cheap, read-only search). |
| `afk` | scaffold | Launcher: `./afk [options]` runs `autorun/autorun.py` (with `caffeinate -i` on macOS). |
| `autorun/settings.json` | scaffold | Allow and deny rules passed to every step with `--settings`. |
| `autorun/` (the rest) | runner | `state-<M>.json`, `logs/`, `runner.log`, `REPORT.md`, `INBOX.md`, `answers/`, `signoff/`, `STOP`, `LOCK`. |

**Single repo** (the folder is the git repo): the runner adds these files to `.git/info/exclude`, which is local and never committed. Otherwise `git stash -u` would stash the runner's own state, and `git add -A` would commit it. `PROGRESS.md` and `autorun/` must not be tracked; `./afk --check` says so if they are.

**Workspace** (the folder holds several repos and is not itself a repo): the files live in the folder, outside every repo. Claude Code does not discover subagents in a folder above a repo's root, so the runner passes each step's agent inline with `--agents`. Sessions you start in the workspace folder itself find the agents normally.

## One slice

```
tester (fresh session) -> builder -> runner: gate, allowed paths, secret scan, any changes?
      -> reviewer (read-only) -> PASS: runner commits to autorun/<M>, updates PROGRESS.md
                              -> FAIL or check failed: builder again with the feedback (2 extra rounds)
      -> still failing: work is stashed (git stash list), slice marked failed, runner moves on
      -> NEEDS_INPUT: work is stashed, question goes to autorun/INBOX.md, slice blocked
```

Every step is a fresh `claude -p --agents <json> --agent <role> --permission-mode auto --permission-prompts none --output-format stream-json`. The runner, not the model, runs gate commands, checks paths, scans for secrets, commits and writes PROGRESS.md. When every slice is done it runs `milestone_gate`, the full Definition of done.

## plan.json

| Field | Meaning |
|---|---|
| `milestone` | For example `M2`. The branch is `autorun/M2`; the state file is `autorun/state-M2.json`. |
| `slices[].id`, `title` | Unique id, short title. |
| `repo` | `.` in a single repo, otherwise the repo folder name. |
| `features`, `spec_refs` | SPEC heading tokens. Those sections are pasted into every prompt. |
| `depends_on` | Slice ids that must be done first. Slices run one at a time, in file order. |
| `paths` | What the slice may change (`src/**`, `*.md`, `docs/`). Changes elsewhere are rejected. |
| `gate` | Quick shell commands; every one must exit 0. `git push`, `sudo`, `rm -rf /` and `curl \| sh` are refused. |
| `tester` | `false` skips the tester, when the slice's test is a script built earlier. |
| `kind`, `wait_for` | `"kind": "human"` plus `"wait_for": ["autorun/signoff/x.txt"]`: a sign-off point that waits for that file. |
| `notes` | Decisions the session must know, because it cannot ask. |
| `milestone_gate` | `{repo: [commands]}`: the full Definition of done, run once at the end. |

Keys starting with `_` are ignored.

## Runner options

`./afk --help` lists them all. The ones you will use:

- `--only <slice>` runs one slice, then stops. `--retry <ids>` resets failed or blocked slices.
- `--check` validates everything without a model call. `--dry-run` prints what would run.
- `--max-hours 10`, `--max-slices N` and `--budget-usd X` (a soft cap on the estimated API-rate cost) stop a run early.
- `--mode acceptEdits`: the fallback when auto mode is not available to you. In that mode, file edits inside the project are allowed, and a shell command runs only if `autorun/settings.json` allows it. Everything else is denied, and the step carries on without it (verified, see VERIFIED.md). Add your test and build commands to the allow list first.
- `--builder-model`, `--reviewer-model`, `--tester-model`. The defaults are sonnet, opus and sonnet.
- `--notify-cmd 'cmd'` receives the message on stdin. `AUTORUN_NTFY_TOPIC=<topic>` sends it to ntfy.sh. Desktop notifications use osascript on macOS and notify-send on Linux.

## Safety, as enforced by the runner

- **Workflow files:** before every step it snapshots `SPEC.md`, `CLAUDE.md`, `PLAN.md`, `PROGRESS.md`, `plan.json`, the agent files, the settings and itself. A changed file is restored and the run halts.
- **HEAD:** must not move during a step (no commits, resets or checkouts by the model).
- **Other repos** of a workspace must not change during a step.
- **Reviewer:** must leave the working tree exactly as it found it.
- **Your own work:** uncommitted changes in a repo stop the run before anything happens. The runner never stashes your own work.
- **One runner at a time:** `autorun/LOCK` makes sure of that.
- **API key:** `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from every step unless you pass `--allow-api-key`.
- **Preflight:** a canary call checks the login and that `CLAUDE.md` is visible. It also checks that the permission mode is the one requested, and that no API key is in use.
- **Deny rules:** the scaffold's settings deny push, commit, reset, checkout, stash, `sudo`, `rm -rf` on `/`, `~` or `..`, and reading `~/.ssh`, `~/.aws` and `.env`. Deny rules are a guardrail, not a sandbox: the docs note that a command written another way can slip past. Hence: a dedicated machine or container without production credentials.

## Usage limits

When a step fails because of a limit, the runner waits and retries the same step. It reads the reset time from the `rate_limit_event` that the stream-json output carries (`status: "rejected"`, `resetsAt`). If that event is missing, it falls back to the message text, such as `You've hit your session limit · resets 3:50pm (Asia/Tokyo)`. It waits 6 hours at most in total (`--max-wait-hours`), then stops and tells you.

## Known risks

- Headless runs load a project's `CLAUDE.md` only in a folder that Claude Code trusts, or a subfolder of one (verified on 2.1.337, see VERIFIED.md). You trust a folder by accepting the prompt in an interactive session there; `/afk-build:start` does that on first use. In an untrusted folder the steps would run without your rules, so the preflight stops the run.

- The headless docs say `--bare` "will become the default for `-p` in a future release". Bare mode skips `CLAUDE.md` and ignores the plan login. The preflight then stops with "Claude did not see CLAUDE.md"; until afk-build adapts, keep Claude Code at a version that passes the preflight.
- Admins can turn auto mode off for an organization. The preflight catches that; use `--mode acceptEdits`.
