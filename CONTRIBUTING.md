# Contributing

Thanks for helping. Keep afk-build small and boring. New here? Look for issues labelled `good first issue`, or ask in [Discussions](https://github.com/shipafk/afk-build/discussions).

1. Run the checks before you open a pull request:
   ```bash
   python3 tests/run_tests.py
   claude plugin validate --strict .
   ```
2. Python standard library only (3.8 or newer). No new dependencies.
3. Everything the skill needs stays inside `skills/start/`, so that copying that folder still works.
4. A change to the runner comes with a test in `tests/run_tests.py`; the fake `claude` in `tests/mock_claude.py` can simulate new cases.
5. Something verified against the real Claude Code goes into `docs/VERIFIED.md`, with the version and date.
6. Keep the README at 60 lines or fewer; details belong in `docs/`.

Report bugs with the runner's last lines from `autorun/runner.log` and your `claude --version`. Leave out logs that contain your code or secrets.
