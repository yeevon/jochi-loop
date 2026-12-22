# STORY-028 · Add `dev/skills/testing/SKILL.md` for jochi-loop test conventions

**Implemented** · Phase A · Depends on: [STORY-027](STORY-027.md) · [Feature 03.1](../FEATURE.md)

Write an agent-neutral testing skill so every agent adding Phase B characterization tests and Phase C unit tests follows the same rules.

## Acceptance criteria

- Add `dev/skills/testing/SKILL.md` with YAML frontmatter containing only `name: testing` and a one-line `description`.
- Cover, concisely and specific to this repo:
  - **Stack:** stdlib `unittest` only; no new dependencies; Python 3 single-quoted style.
  - **Choosing the layer:** direct unit tests for pure logic (`workflow`, `agents`, and after Phase C `checks`, `state`, `workspace` against a throwaway git dir); harness scenario tests only for behavior that needs a real git repo, stub agent, and check subprocess.
  - **Harness rules:** use `tests/harness.py`; every run test audits `git log --format=%s <base>..<branch>` for exactly `state['passes']` commits starting with `ralph <run_id> `, raising `AssertionError` (never bare `assert`); CLI subprocess runs are audited too.
  - **Safety:** tests pass under `python3 -O -B`; everything lives in `tempfile.TemporaryDirectory()`; no `.ralph/` is ever left in `jochi-loop`.
  - **Characterization tests:** pin current behavior, including surprising behavior, with a one-line comment saying it is pinned; if the behavior is a defect, file `BUG-NNN` instead of silently asserting it.
  - **Determinism:** no sleeps except to trigger a timeout, using the smallest timeout that works (for example `timeout=1`); prefer `subTest` tables for input variants; check-queue tests should not script agent writes that the queued result ignores.
  - **Bug fixes:** every `BUG-NNN` fix ships a regression test reproducing the original condition.
  - **Registration and verification:** new test modules are added to `ralph/requirements.json`; run `python3 -B -m unittest discover -v`, `python3 -B ralph/check.py`, `python3 -O -B ralph/check.py`, and `python3 -B dev/coverage.py`.
- No vendor or agent product names in the skill text.

## Review case

Read the skill and confirm each rule maps to an existing repo convention or a Phase B/C need, with no TypeScript/Node-specific guidance and no vendor names.
