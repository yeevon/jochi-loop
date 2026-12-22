---
name: refactoring
description: Behavior-preserving refactor checklist for jochi-loop: baseline, one move per commit, acyclic imports, parity check.
---

# Refactoring jochi-loop

Use for every extraction or cleanup commit in Feature 03.1 Phase C.

## Rule
Refactors change structure, never observable behavior: stop reasons, error messages, `.jochi/state.json` schema and values, `progress.md` lines, commit subjects, CLI output and exit codes.

## Baseline first
Before the first change, all verification commands pass (`python3 -B -m unittest discover -v`, `python3 -B jochi/check.py`, `python3 -O -B jochi/check.py`) and `python3 -B dev/coverage.py --save` has recorded the baseline.

## Tested-surface audit
- Grep `tests/` for every symbol you move.
- Keep the module-level and `Runner` names tests use (`Runner`, `Stop`, `failure_id`, `start`, `one_pass`, `run`, `dry_run`, `ready_steps`, `next_ready_step`, `prompt`, `_prepare_config`, `.state`, `.workflow`).
- Do not add delegate wrappers that a later story deletes. Call the extracted function directly.

## One move per commit
Extract, update call sites, run the suite, commit. Never mix a move with a cleanup.

## Dead code
Remove code only when a test or a trace run proves it unreachable or duplicate, and say how in the commit message.

## Module boundaries
- Keep the import graph acyclic: `workflow` at the base; `agents`, `workspace`, `checks` import `workflow`; `checks` imports `state`; `runner` imports all.
- Pure modules take explicit arguments (`workdir`, `runs_dir`, state dicts) and return values. They do not print, read `self.root`, or mutate caller lists.
- Each extraction adds a direct unit-test module and registers it in `jochi/requirements.json`.

## Scope guard
- No fixes for `features/backlog/WATCH-*` items.
- No new flags or schema changes.
- No speculative abstractions for concurrency work.

## Parity check
- Run the pre-refactor test suite unmodified from a temporary `git worktree` of `main`. Never `git checkout main -- tests/` in the working tree.
- On identical stub runs, compare `--dry-run` output, `.jochi/state.json`, `.jochi/progress.md` format, and commit subjects between `main` and the branch.
- `python3 -B dev/coverage.py --compare dev/coverage-baseline.json` must report no drop.
- Finish with the guard-inventory audit from `dev/skills/review/SKILL.md`.
