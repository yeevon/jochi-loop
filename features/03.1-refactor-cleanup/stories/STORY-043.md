# STORY-043 · Remove dead and duplicate guards in `ralph/runner.py`

**Implemented** · Phase C · Depends on: [STORY-042](STORY-042.md) · [Feature 03.1](../FEATURE.md)

Remove only the logic Phase B proved dead or duplicated, keeping every guard that protects a real path.

## Acceptance criteria

- **`blocked.json` on resume:** replace the two inline checks with one shared helper, keeping **both** call sites — before the branch switch (`_validate_resumable`, required so `--resume --dry-run` validates without touching git) and after the switch in `start()` (catches a blocker present only on the run branch, pinned in STORY-037).
- **Pass limit on resume:** keep the pre-switch check in `start()`; remove the unreachable duplicate in `run()` (documented in STORY-038).
- **Lazy agent setup:** remove the unreachable `_prepare_agent` fallback in `Runner.invoke()` (documented in STORY-038).
- **`one_pass()` early return:** keep current behavior unchanged (pinned in STORY-036); do not add a `save()`.
- Remove unused imports and any wrapper left over from STORY-039–042 across `ralph/*.py`; confirm the import graph is acyclic (`workflow` ← `agents`, `workspace`, `checks`; `checks` ← `state`; all ← `runner`).
- Each removal's commit message names the Phase B test or STORY-038 note proving it safe.

## Review case

Review `git diff main...HEAD -- ralph/` against the guard inventory in `dev/skills/review/SKILL.md`; confirm `ralph/runner.py` line count and nesting dropped, the STORY-037 post-switch blocker test still passes, and `dev/coverage.py --compare dev/coverage-baseline.json` reports no drop beyond the removed dead lines.
