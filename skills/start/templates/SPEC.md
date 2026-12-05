# {{PRODUCT}}: SPEC v1

> **Status:** DRAFT. The interview is not finished; run /afk-build:start to continue it.
> Headings carry stable tokens (`3.3`, `F-17`, `9`). The runner cuts spec excerpts by these tokens, so never renumber a section once planning has started. Add new features at the end.

## 1. Outcome

**Pitch.** One sentence: what it is and for whom.

**Who it is for.** The users, in a few lines.

**Success looks like.** Measurable outcomes, numbered M-1, M-2 ...

## 2. Scope

**In scope (v1)**

1. ...

**Explicitly OUT of scope** (binding: nothing here gets built)

1. ...

## 3. Fixed decisions (do not revisit)

### 3.1 Decision log

| ID | Decision | Why |
|---|---|---|
| D-01 | ... | ... |

### 3.2 Stack and pinned versions

| Part | Choice | Version |
|---|---|---|
| Language | ... | ... |

### 3.3 Dependencies

**Allowed:** ...

**Forbidden:** ...

Anything not listed here: stop and ask.

### 3.4 Repositories and layout

Layout: single repo (this folder is the git repo) | workspace (this folder holds the repos below).

| Repo | Holds |
|---|---|
| `.` | ... |

### 3.5 Milestones and gates

| Milestone | Content (features) | Gate to pass |
|---|---|---|
| M0 | F-01 | ... |

### 3.6 Never rules

- ...

### 3.7 Stop and ask

- ...

## 4. Users and flows

### 4.1 ...

## 5. Data model

## 6. Interfaces

## 7. Features

### F-01 {{FEATURE}} | P0 | depends on: none
Milestone M0.
**Behavior:** What it does, in plain words.
**Acceptance:**
1. Given ..., when ..., then ...
2. Failure: given ..., then ...
**Edge cases:** ...

## 8. Non-functional

## 9. Definition of done

A milestone is done when every command below exits 0 on a clean checkout, with no skipped tests.

**`.`**

```bash
the exact command that runs all tests
```

## 10. Open questions

The builder asks about these and does not guess. "Default" is what the spec assumes until answered.

| ID | Question | Default until answered | Needed by |
|---|---|---|---|
| Q-01 | ... | ... | M1 |
