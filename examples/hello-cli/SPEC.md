# hello-cli: SPEC v1

> **Status:** complete (2026-12-05). A tiny sample project for trying afk-build.
> Headings carry stable tokens (`3.3`, `F-01`, `9`). The runner cuts spec excerpts by these tokens.

## 1. Outcome

**Pitch.** A command-line greeter that says hello to a name.

**Who it is for.** People trying afk-build for the first time.

**Success looks like.** M-1: `python3 hello.py Ada` prints `Hello, Ada!`.

## 2. Scope

**In scope (v1)**

1. Greet a name given on the command line, or the world when none is given.
2. An optional `--shout` flag.

**Explicitly OUT of scope**

1. Configuration files, translations, colours.
2. Any third-party package.

## 3. Fixed decisions (do not revisit)

### 3.1 Decision log

| ID | Decision | Why |
|---|---|---|
| D-01 | One file, `hello.py`, standard library only | Keep the sample tiny |

### 3.2 Stack and pinned versions

| Part | Choice | Version |
|---|---|---|
| Language | Python | 3.8 or newer |
| Tests | `unittest` (standard library) | built in |

### 3.3 Dependencies

**Allowed:** the Python standard library.

**Forbidden:** everything else.

### 3.4 Repositories and layout

Layout: single repo (this folder is the git repo).

| Repo | Holds |
|---|---|
| `.` | `hello.py` and `tests/` |

### 3.5 Milestones and gates

| Milestone | Content (features) | Gate to pass |
|---|---|---|
| M0 | F-01, F-02 | All tests pass |

### 3.6 Never rules

- Never add a third-party package.
- Never weaken, skip or delete a test.

### 3.7 Stop and ask

- The spec is silent or ambiguous about a behaviour.

## 4. Users and flows

### 4.1 Greet

The user runs `python3 hello.py <name>` and reads one line of output.

## 6. Interfaces

### 6.1 Command line

`python3 hello.py [--shout] [name]`. Output goes to standard output, followed by a newline. The exit code is 0.

## 7. Features

### F-01 Greet | P0 | depends on: none
Milestone M0.
**Behavior:** `hello.py` prints `Hello, <name>!` for the first argument, or `Hello, world!` without one. The logic lives in a function `greet(name=None) -> str` so tests can call it directly.
**Acceptance:**
1. Given the argument `Ada`, when `hello.py` runs, then it prints `Hello, Ada!` and exits 0.
2. Given no argument, then it prints `Hello, world!`.
3. Failure: given an empty argument `""`, then it prints `Hello, world!`, not `Hello, !`.
**Edge cases:** surrounding spaces in the name are trimmed.

### F-02 Shout | P1 | depends on: F-01
Milestone M0.
**Behavior:** with `--shout`, the whole greeting is printed in capital letters. `greet` gains a parameter `shout=False`.
**Acceptance:**
1. Given `--shout Ada`, then it prints `HELLO, ADA!`.
2. Given `--shout` alone, then it prints `HELLO, WORLD!`.
3. Failure: given an unknown flag `--whisper`, then it exits with code 2 and prints a usage line to standard error.
**Edge cases:** `--shout` may come before or after the name.

## 8. Non-functional

Runs in under a second on any machine with Python 3.8 or newer.

## 9. Definition of done

A milestone is done when every command below exits 0 on a clean checkout, with no skipped tests.

**`.`**

```bash
python3 -m unittest discover -s tests -q
```

## 10. Open questions

| ID | Question | Default until answered | Needed by |
|---|---|---|---|
| Q-01 | Should names keep their original capitalisation? | Yes, print them as typed | M0 |
