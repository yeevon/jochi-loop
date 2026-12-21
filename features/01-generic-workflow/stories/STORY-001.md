# STORY-001 · Remove Goblin Return imports and story-only files

**Implemented** · Depends on: None · [Feature 01](../FEATURE.md)

Remove all imports, hooks, and leftover files tied to `goblin-return-rpg` so `ralph` can be imported cleanly inside `jochi-loop` using only the Python standard library.

## Acceptance criteria

- Remove imports of `evaluation.preflight`, `evaluation.stage`, `evaluation.review.explanation`, `evaluation.baseline.freeze`, `ralph.models`, and `ralph.iterations` from `ralph/runner.py`.
- Add a small standard-library JSON loader helper (rejecting duplicate keys) inside `ralph` to replace `ralph.models.load`.
- Remove Goblin Return-specific files that are no longer part of the generic runner: `ralph/iterations.py`, `ralph/stages.json`, and `ralph/REVIEW_PROMPT.md`.
- Remove the hardcoded stage-0 plan-freeze hook (`plan_hook` / `after_plan`), `story/daily-sources.json` lookup, `stage_review` / `REVIEWED` special-casing, and `stages.json`-based Codex profile checks (`profile` / `check_profiles` / `codex_home`) from `ralph/runner.py`. Keep the bare `codex exec` invocation until Feature 02 replaces it with declarative agent configuration.
- `python3 -c "import ralph.runner"` succeeds in `jochi-loop` with no third-party packages installed.

## Review case

Run `python3 -c "import ralph.runner"` in a clean environment with stdlib Python only, and grep `ralph/` to confirm zero references to `evaluation`, `story/`, `audit/days`, `stages.json`, or `codex_home` remain.
