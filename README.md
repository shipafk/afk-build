<p align="center">
  <img src=".claude-plugin/icon.png" width="96" alt="afk-build icon: a moon and a check mark">
</p>

<h1 align="center">afk-build</h1>

<p align="center">
  <b>Turn an idea into tested, reviewed, committed code while you are away from the keyboard.</b><br>
  A Claude Code plugin: a spec interview, one approved plan per milestone, and an unattended runner that builds slice by slice.
</p>

<p align="center">
  <a href="https://github.com/shipafk/afk-build/actions/workflows/test.yml"><img src="https://github.com/shipafk/afk-build/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/shipafk/afk-build/releases"><img src="https://img.shields.io/github/v/release/shipafk/afk-build?label=release" alt="latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-blue" alt="Python 3.8+">
  <a href="https://code.claude.com/docs/en/plugins"><img src="https://img.shields.io/badge/Claude%20Code-plugin-d97757" alt="Claude Code plugin"></a>
  <a href="https://github.com/shipafk/afk-build/stargazers"><img src="https://img.shields.io/github/stars/shipafk/afk-build?style=social" alt="GitHub stars"></a>
</p>

<p align="center">
  <img src="docs/assets/demo.svg" width="820" alt="A real afk-build run of one slice: preflight, tester, builder, gate, reviewer PASS, commit">
</p>

You answer a short interview and approve each plan. Fresh Claude Code sessions then write failing tests, make them
pass and get an independent review, while a plain Python script (the runner) checks every slice and commits it to a
review branch. It asks instead of guessing, waits out usage limits, and never pushes.

## Install

Needs Claude Code 2.1.259+, Python 3.8+ and git. In a terminal:

```bash
claude plugin marketplace add shipafk/afk-build
claude plugin install afk-build@afk-build
```

Or copy the folder `skills/start` to `~/.claude/skills/afk-build`; the command is then `/afk-build`.

## Quick start

1. Open Claude Code in an empty folder, or your repo, and type `/afk-build:start`. Answer the interview; it writes `SPEC.md`.
2. Type `/afk-build:start` again until it shows a run command. It sets up the project and plans the first milestone; you approve the plan.
3. Run what it shows: `./afk --only M0-1` to watch the first slice, then `./afk` to leave it running.

Whenever you are unsure, `/afk-build:start` names the one next step. To see it work first, try the sample in [examples/hello-cli](examples/hello-cli).

*Milestone*: features with a checkable result. *Slice*: a small piece of one. *Gate*: commands that must succeed. *Headless*: `claude -p`.

## How it works

```mermaid
flowchart LR
    I["/afk-build:start<br/>interview"] --> S[SPEC.md]
    S --> P["plan one milestone<br/>you approve"]
    P --> J[plan.json]
    J --> T
    subgraph R["./afk runs one slice at a time, a fresh session per step"]
        T["tester<br/>writes failing tests"] --> B["builder<br/>makes them pass"]
        B --> G{"runner checks<br/>gate, paths, secrets"}
        G -- fail --> B
        G -- ok --> V{"reviewer<br/>read-only"}
        V -- FAIL --> B
    end
    V -- PASS --> C["commit on<br/>autorun/milestone"]
    B -. unsure .-> Q["question in<br/>autorun/INBOX.md"]
```

- **Spec first.** The interview produces `SPEC.md`: fixed decisions, milestones with gates, features with numbered acceptance criteria, a Definition of done made of exact commands, never-rules, and open questions with defaults.
- **Fresh context per step.** Every tester, builder and reviewer step is a new `claude -p` session that gets only the spec sections its slice needs, plus the decisions you already made.
- **The runner decides, not the model.** It runs your gate commands, rejects changes outside the slice's allowed paths, scans for secrets, and commits only after the reviewer says PASS. After two failed fix rounds it stashes the work and moves on.
- **It asks instead of guessing.** A step that hits an open question parks its slice and writes the question to `autorun/INBOX.md`; you answer in a file and the slice resumes. Sign-off points wait for you.
- **It runs all night.** It waits out usage limits, honours a STOP file, notifies you when it needs you, and stops on its own.

## Why not one long session, or a loop around `claude -p`?

| | One long session | A loop around `claude -p` | afk-build |
|---|---|---|---|
| Context | grows until it is compacted | fresh each time; you carry state yourself | fresh per step, with the spec excerpt and your recorded decisions |
| Proof it works | the model reports success | the model reports success, unless you add checks | your gate commands, run by the runner, must exit 0 |
| Review | self-review | none, unless you add it | a separate read-only reviewer answers PASS or FAIL |
| When unsure | asks in the chat, so you must be there | carries on | parks the slice, asks in INBOX, other slices continue |
| Git | edits your working tree | whatever your script does | one commit per accepted slice on `autorun/<milestone>`; never pushes |

## The overnight run

In the morning you find one commit per slice on the branch `autorun/<milestone>`, a summary in `autorun/REPORT.md`,
questions in `autorun/INBOX.md` (answer in `autorun/answers/<slice>.md`, then run `./afk`) and a desktop notification.
Stop it any time with `touch autorun/STOP`. It works with any language, because the gates are your own commands, and with
a single repo or a folder of several repos.

## Safety

- Run it on its own branch (it uses `autorun/<milestone>`), on a machine or container with no production credentials.
- It never pushes and never uses `--dangerously-skip-permissions`. Steps run in auto permission mode with deny rules for push, commit, reset, sudo and `~/.ssh`.
- The runner, not the model, checks every change: allowed paths, secret scan, workflow files untouched, no commits by the model.

## Cost and limits (Anthropic's pages as read on 2026-12-05; check the current terms yourself)

- Signed in with a Claude plan, `claude -p` "still draw[s] from your subscription limits" ([Agent SDK with your plan](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)).
- Plans have a five-hour session limit and weekly limits ([usage limits](https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work)); an overnight run can use up a weekly limit. The runner waits for a reset, then goes on.
- With `ANTHROPIC_API_KEY` set, Claude Code uses it and you pay API charges ([Claude Code with your plan](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan)). The runner removes it unless you pass `--allow-api-key`.
- Plan limits "assume ordinary, individual usage" ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). Dollar figures in the report are client-side estimates ([headless docs](https://code.claude.com/docs/en/headless)).

## Troubleshooting

- "did not see this project's CLAUDE.md": open `claude` once in the project folder and accept the trust prompt.
- "permission mode 'default'": auto mode is off for you. Use `./afk --mode acceptEdits` and allow your test commands in `autorun/settings.json`.
- "has uncommitted changes": commit or stash your own work; the runner never touches it.
- A slice failed: read `autorun/REPORT.md`, then `./afk --retry <slice>`. Its work is kept in `git stash list`.
- "Files outside this slice's allowed paths": add build output (`__pycache__/`, `node_modules/`) to `.gitignore`.

## Status

Tested on macOS with Claude Code 2.1.337, with mock and real runs: see [docs/VERIFIED.md](docs/VERIFIED.md). Linux runs
the mock test suite in CI. Windows and WSL are not supported. Not yet verified: real runs on Linux, a live usage-limit
wait, auto mode turned off by an admin, and the planned bare-mode default for `claude -p`.

## Community

- Questions and show-and-tell: [Discussions](https://github.com/shipafk/afk-build/discussions). Bugs and ideas: [issues](https://github.com/shipafk/afk-build/issues).
- Contributions are welcome: [CONTRIBUTING.md](CONTRIBUTING.md). Please follow the [code of conduct](CODE_OF_CONDUCT.md).
- If afk-build saves you a night of work, star the repo so others can find it, and watch its releases for new versions.

## License

MIT, see [LICENSE](LICENSE). The runner, plan.json fields and safety checks in detail: [docs/how-it-works.md](docs/how-it-works.md).
