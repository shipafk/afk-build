# Step: scaffold (creates the project files)

1. Read SPEC 3.4 (layout and repos) with `grep -n '### 3.4' SPEC.md` and a ranged read.
2. Repos. Ask before creating anything.
   - Single repo: if this folder is not a git repo yet, run `git init`.
   - Workspace: create each repo folder listed in 3.4 that is missing, and `git init` it.
3. Run `python3 <skill folder>/scripts/afk.py scaffold` (write it exactly so). It never overwrites a file, and it lists what it created and what it kept. In a single repo it also adds the workflow files to `.git/info/exclude`, so they stay out of git.
4. Make sure each repo's `.gitignore` covers what builds and tests create (for example `__pycache__/`, `node_modules/`, `dist/`, `target/`). The runner rejects a slice that leaves untracked files outside its `paths`. Offer to add the missing lines, and commit them with the user's go-ahead.
5. If it warns that a repo has no commits, ask, then run the command it prints (`git -C <repo> commit --allow-empty -m "Initial commit"`).
6. Review two files with the user, briefly:
   - `CLAUDE.md`: its Never and Stop-and-ask lists come from SPEC 3.6 and 3.7, and its commands from SPEC 9. If SPEC 9 has only slow commands, add a quick test loop. Keep the file short, because every session loads it.
   - `autorun/settings.json`: the allow rules are the exact Definition of done commands. Add the commands agents will also need while working, such as the test runner with arguments. These rules matter only when the run uses `--mode acceptEdits`, the fallback for when auto mode is not available. Never remove a deny rule.
7. If `CLAUDE.md` or an agent file already existed, it was kept. With the user's consent, merge in the missing sections by hand; `python3 <skill folder>/scripts/afk.py show CLAUDE.md` (or `show agents/tester.md`) prints the template.
8. Run status again and end with its Next line.
