# STORY-029 · Add `dev/skills/refactoring/SKILL.md` for behavior-preserving refactors

**Implemented** · Phase A · Depends on: [STORY-027](STORY-027.md) · [Feature 03.1](../FEATURE.md)

Write an agent-neutral refactoring skill that turns the Phase C rules into a checklist an agent follows on every extraction commit.

## Acceptance criteria

- Add `dev/skills/refactoring/SKILL.md` with YAML frontmatter containing only `name: refactoring` and a one-line `description`.
- Cover, concisely and specific to this repo:
  - **Rule:** refactors change structure, never observable behavior (stop reasons, error messages, `.ralph/state.json` schema/values, `progress.md` lines, commit subjects, CLI output and exit codes).
  - **Baseline first:** all verification commands pass and `dev/coverage.py --save` is recorded before the first change.
  - **Tested-surface audit:** grep `tests/` for every symbol being moved; keep the module-level and `Runner` names tests use; do not add delegate wrappers that a later story deletes.
  - **One move per commit:** extract, update call sites, run the suite, commit; never mix a move with a cleanup.
  - **Dead code:** remove only code a test or trace run proves unreachable, and say how in the commit message.
  - **Module boundaries:** keep the import graph acyclic (`workflow` at the base; `runner` at the top); pure modules take explicit arguments (`workdir`, `runs_dir`, state dicts) and return values instead of printing or mutating caller lists.
  - **Scope guard:** no fixes for `features/backlog/WATCH-*` items, no new flags, no speculative abstractions for Feature 04.
  - **Parity check:** run the pre-refactor test suite unmodified from a temporary `git worktree` (never `git checkout main -- tests/` in the working tree) and compare stub-run outputs.
- No vendor or agent product names in the skill text.

## Review case

Read the skill and confirm it gives an agent enough to execute STORY-039 through STORY-043 without consulting this feature doc, and that it contains nothing contradicting the root global rules (stdlib only, smallest change, no unrequested commits).
