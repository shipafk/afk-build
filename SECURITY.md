# Security

Please report vulnerabilities privately through
[GitHub private vulnerability reporting](https://github.com/shipafk/afk-build/security/advisories/new), not in a public issue.
Include your afk-build version, `claude --version`, your OS, and the steps to reproduce.

Only the latest release gets fixes.

In scope: the runner (`skills/start/scripts/autorun.py`), `afk.py`, and the permission rules and safety checks the
templates set up. Keep in mind that Claude Code's deny rules are a guardrail, not a sandbox: a command written another
way can get past them, which is why the README asks you to run afk-build on a machine without production credentials.
Reports of a check in the runner itself that can be bypassed are very welcome.
