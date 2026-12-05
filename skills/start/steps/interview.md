# Step: interview (writes SPEC.md)

Goal: a complete `SPEC.md` in the project root, written from a short plain-chat interview. Start from the SPEC template printed below this guide: copy its structure and headings exactly, never its placeholder text.

## How to ask

- Plain chat, not a form. Ask one batch at a time (5 questions at most), numbered, so the user can answer "2: no".
- Every question offers a default in brackets, worked out from what you already know. "defaults" accepts the whole batch.
- After each batch, write what you learned into SPEC.md and keep `Status: DRAFT`, so an interrupted interview is never lost.
- If SPEC.md already exists as a draft, read it and continue with the first unfinished batch. Do not ask again what it already answers.
- If the folder already holds code, look at it first (README, package files, tests) and offer defaults that match it.

## Batches

1. **Scope** (SPEC 1, 2): what it is and for whom, in one sentence; what v1 must do; what is explicitly out of scope [offer 3 to 4 likely candidates]; how you will know it works [offer measurable outcomes].
2. **Stack and repos** (3.2, 3.3, 3.4): language, framework and pinned versions [offer the current stable ones]; allowed and forbidden dependencies [default: standard library and the chosen framework only; anything else is asked first]; layout [default: a single repo in this folder]; repo names, if it is a workspace.
3. **Milestones and gates** (3.5, 9): propose M0 to Mn. M0 is the smallest thing that runs end to end; later milestones hold 3 to 10 features each, and each has a gate (an observable result). The Definition of done is the exact commands per repo that must exit 0 [defaults by stack: Python `python3 -m unittest discover -s tests -q` or `pytest -q`; Node `npm test`; Go `go vet ./... && go test ./...`; Rust `cargo test`]. Ask where a human sign-off is needed [default: the end of each milestone with a user interface].
4. **Never rules and stop-and-ask** (3.6, 3.7): offer defaults the user can edit. Never: add a dependency that 3.3 does not list; commit secrets; weaken, skip or delete a test; push or force-push; touch production systems or real credentials. Stop and ask: the spec is silent or ambiguous; a new dependency; a change to a fixed decision; deleting or migrating user data.
5. **Open questions** (10): everything still undecided, each with a default until answered and the milestone that needs the answer.

## Features (SPEC 7)

- Split v1 into features F-01, F-02 and so on, each small enough for one builder session.
- Show the list (id, title, milestone, depends on) and adjust it with the user before writing the blocks.
- Each block uses exactly this shape, because the runner cuts it out by its heading:

```
### F-03 Export as CSV | P0 | depends on: F-01, F-02
Milestone M1.
**Behavior:** what it does, in plain words.
**Acceptance:**
1. Given ..., when ..., then ...
2. Failure: given ..., then ...
3. (manual) Given ..., then a person sees ...
**Edge cases:** ...
```

- Every feature has at least one `Failure:` criterion. Mark criteria that only a person can check with `(manual)`.
- Fill sections 4, 5, 6 and 8 only as far as the features need. Short is fine.

## Finish

1. Replace the status line with `> **Status:** complete (YYYY-MM-DD).`
2. Check the tokens: `grep -nE '^#{2,3} ' SPEC.md` must show sections 1 to 10, 3.1 to 3.7 and every F-xx.
3. Run status again and end with its Next line.
