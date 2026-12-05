# Step: run (ready, running, needs-you, failed, gate)

You do not start runs: show the user the exact commands from the status, in plain words.

- **ready, nothing run yet.** The project folder must be trusted by Claude Code (this interactive session asked for that), otherwise the preflight stops with "did not see this project's CLAUDE.md". First the supervised run, `./afk --only <id>`: one slice while they watch, usually 10 to 40 minutes. It stops when the slice is committed or needs them. Then the overnight run, `./afk`: it works through the slices one by one and stops on its own. In the morning they find commits on the branch `autorun/<M>` in each repo, `autorun/REPORT.md`, `autorun/INBOX.md` and a desktop notification. Remind them: run it on a machine or container without production credentials, and it never pushes.
- **ready, in progress.** `./afk` continues where it stopped.
- **running.** Show the log lines, and say how to stop it after the current step: `touch autorun/STOP` (delete the file before the next run).
- **needs-you.** Show each question from INBOX.md and help the user decide. Write the answer to `autorun/answers/<id>.md` only with their explicit go-ahead, or let them write it. For a sign-off, show the slice's notes from plan.json (what to check) and the file to create. Then `./afk`.
- **failed.** Summarize `autorun/REPORT.md` and the last result line of the builder and reviewer logs in `autorun/logs/<slice>/` (the final JSON line of each `.jsonl` file; do not dump logs). The failed work is in the repo's `git stash list`. Offer three ways on: retry as is (`./afk --retry <ids>`); clarify the slice's notes in plan.json (plan mode, user approval), then retry; or split the slice.
- **gate.** Every slice is done, but the milestone gate failed. Show the failing command from REPORT.md. With the user's approval, fix it in this session on the branch `autorun/<M>` and commit. Then `./afk`.

Useful runner options (`./afk --help`): `--max-hours`, `--max-slices`, `--budget-usd` (a soft cap on the estimated API-rate cost), `--mode acceptEdits` (when auto mode is not available), `--notify-cmd`. Setting `AUTORUN_NTFY_TOPIC` sends phone notifications through ntfy.sh.

End with the Next line.
