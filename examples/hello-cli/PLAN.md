# M0 plan: hello-cli

## Context
M0 delivers F-01 (greet) and F-02 (`--shout`) in one file, `hello.py`, with `unittest` tests in `tests/`. The repo starts empty apart from this sample's README.

## Slices

| # | Slice | Covers | Depends on | Tester |
|---|---|---|---|---|
| M0-1 | Greet a name | F-01 AC1 to AC3, edge case | none | on |
| M0-2 | The `--shout` flag | F-02 AC1 to AC3, edge case | M0-1 | on |

Each slice's gate is `python3 -m unittest discover -s tests -q`, and so is the milestone gate (SPEC 9).

## Questions and defaults
Q-01 is not answered, so the default applies: names are printed as typed.

## Verification
`python3 -m unittest discover -s tests -q` passes on the branch `autorun/M0`, and `python3 hello.py --shout Ada` prints `HELLO, ADA!`.
