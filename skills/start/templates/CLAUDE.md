# {{PROJECT}}: working rules for Claude

Made by afk-build from SPEC.md. Keep it short: every session loads this file.

## Layout

{{LAYOUT}}

## Read first, every session

1. `PROGRESS.md`: current milestone, done work, answered questions, manual checks owed, deferred work.
2. Then only the SPEC sections the task needs. Never read SPEC.md whole: find a section with `grep -nE '^### F-17|^## 5' SPEC.md` and Read only that line range.

## Authority

- The spec wins over your assumptions. Decisions in SPEC 3.1 are closed: do not propose alternatives.
- If the spec is silent, ambiguous or contradicts itself, stop and ask. Do not invent.
- SPEC 2 "Explicitly OUT of scope" is binding.

## Per-feature workflow

1. Find the feature F-xx and its milestone (SPEC 3.5). Confirm every feature in its `depends on` is done in PROGRESS.md.
2. Tests first, from the numbered Acceptance criteria. Every criterion, failure cases included, gets at least one test. Criteria marked "(manual)" go under "Manual checks owed" in PROGRESS.md; do not fake them.
3. Implement only the Behavior and Edge cases in that block.
4. Run the Definition of done below. Every command exits 0, with no skipped tests. Fix the cause of a failure; never weaken a test or loosen a check.
5. Update PROGRESS.md (three lines at most per feature). Start each commit message with the feature id, for example `F-17: overlap warnings`.

## Definition of done (SPEC 9)

{{COMMANDS}}

## Never

{{NEVER}}
- Never push, force-push, run `git reset --hard`, or delete anything outside the project.
- Never put secrets in code, logs, test output or git.

## Stop and ask

{{STOP_ASK}}
- Any SPEC 10 question whose "Needed by" milestone has arrived and is not answered in PROGRESS.md. Until then use its stated default.

## Subagents and the runner

- `tester` writes failing tests from a feature's Acceptance list. `builder` implements one feature or slice. `reviewer` is read-only and answers PASS or FAIL. `Explore` is a cheap read-only searcher.
- `./afk` runs plan.json unattended, one fresh session per step. The runner runs the gates, commits to the branch `autorun/<milestone>` and never pushes. Its questions go to `autorun/INBOX.md`.
- Subagent replies stay under 15 lines.
