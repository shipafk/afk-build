# Step: plan (one milestone: PLAN.md and plan.json)

Plan exactly one milestone: the first one in SPEC 3.5 that PROGRESS.md does not list as done. The user approves every plan.

0. If the status says a milestone was just completed: remind the user to review the branch `autorun/<M>` and merge it themselves. Every repo must be on a branch that contains that work before the next run, because the next milestone's branch starts from whatever is checked out. If SPEC 3.5 has no milestone left, tell the user v1 is complete and stop.
1. Switch to plan mode with the EnterPlanMode tool. If that is not possible, ask the user to press Shift+Tab until plan mode is on.
2. Read `PROGRESS.md`, then SPEC 3.5, then only what this milestone needs: each feature block, the sections they reference, SPEC 9 and 10. Use the Explore subagent for lookups across many files. Look at the repos to see what already exists.
3. Ask about every SPEC 10 question that this milestone needs and that PROGRESS.md does not answer, in a single batch with the defaults.
4. Cut the milestone into slices with these rules:
   - A slice is one fresh session each for the tester (unless `"tester": false`), the builder (up to 3 rounds) and the reviewer. Keep it to one feature, or a clearly bounded part of one.
   - `depends_on` orders the slices. The runner runs one slice at a time, in file order, once its dependencies are done.
   - `"tester": false` only when the slice's test is a script or suite built in an earlier slice. Name it in `notes`.
   - `paths` lists what the slice may touch (`src/**`, `tests/**`, `package.json`). The runner rejects changes outside it.
   - `gate` holds quick, scoped commands (seconds, not minutes) that prove the slice, such as its tests. Every command must exit 0. Never `git push`, `sudo`, `rm -rf` or `curl | sh`.
   - `milestone_gate` is the full Definition of done from SPEC 9, per repo. It runs once, after the last slice.
   - Human checkpoints: `"kind": "human"`, `"wait_for": ["autorun/signoff/<name>.txt"]`, and `notes` that tell the owner exactly what to check. Use them for looks, product calls, and before a lot of later work builds on an early direction.
   - `features` and `spec_refs` are SPEC heading tokens (`F-03`, `6.2`). The runner pastes those sections into every prompt, so list what the slice needs and no more.
   - `notes` carry the decisions and defaults the session must know, because it cannot ask.
   - `repo` is `.` in a single repo, otherwise the repo folder name.
5. The plan you present is what goes into PLAN.md: context (what the milestone delivers and what you found on disk), the slice table (id, title, covers, depends on, tester), notes per slice, criteria coverage (every Acceptance criterion mapped to a slice, with manual ones listed), questions and defaults adopted, and how the milestone is verified. Add the plan.json content at the end.
6. Exit plan mode (ExitPlanMode) to ask for approval. Revise until the user approves.
7. After approval, write `PLAN.md` and `plan.json` in the project root (format: the plan.json template printed below this guide). Record the answers in PROGRESS.md under "Decisions and answered questions", and update "Current milestone". Then run the `--check` command the status printed (for example `./afk --check`), and fix every error until it prints OK. Fix "no paths list" warnings too.
8. Run status again and end with its Next line.
