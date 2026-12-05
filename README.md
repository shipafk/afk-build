# afk-build

Turn an idea into finished code through long, unattended Claude Code runs. You answer an interview and approve one plan
per milestone; Claude writes tests, code and reviews slice by slice, and a Python script (the runner) checks and commits each.

## Install

Needs Claude Code 2.1.259+, Python 3.8+ and git. Tested on macOS; Linux runs the mock tests in CI; no Windows or WSL.
```bash
claude plugin marketplace add shipafk/afk-build
claude plugin install afk-build@afk-build
```

Or copy the folder `skills/start` to `~/.claude/skills/afk-build`; the command is then `/afk-build`.

Unverified so far: real runs on Linux, a live usage-limit wait, auto mode turned off by an admin, bare-mode `claude -p`.

## Use

1. Open Claude Code in an empty folder, or your repo, and type `/afk-build:start`. Answer the interview; it writes `SPEC.md`.
2. Type `/afk-build:start` again until it shows a run command. It sets up the project and plans the first milestone; you approve the plan.
3. Run the command it shows. Whenever you are unsure, `/afk-build:start` names the one next step.

*Milestone*: features with a checkable result. *Slice*: a small piece of one. *Gate*: commands that must succeed. *Headless*: `claude -p`.

## The overnight run
```bash
./afk --only M0-1   # watch the first slice (10 to 40 minutes)
./afk               # then leave it running
```

Per slice: a tester writes failing tests, a builder makes them pass, the runner runs the gate, a read-only reviewer says
PASS or FAIL. In the morning: one commit per slice on the branch `autorun/<milestone>`, `autorun/REPORT.md`, questions in
`autorun/INBOX.md` (answer in `autorun/answers/<slice>.md`, then `./afk`) and a desktop notification. Stop: `touch autorun/STOP`.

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

## License

MIT (LICENSE). Contributing: CONTRIBUTING.md. Details: docs/how-it-works.md. Real-run record: docs/VERIFIED.md.
