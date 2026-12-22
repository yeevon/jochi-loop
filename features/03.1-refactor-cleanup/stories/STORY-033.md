# STORY-033 · Remove redundant tests and fix brittle hygiene checks

**Implemented** · Phase B · Depends on: [STORY-032](STORY-032.md) · [Feature 03.1](../FEATURE.md)

Trim tests that duplicate others or test nothing meaningful, and make hygiene checks precise, so the Phase C parity baseline is lean and will not fail on harmless docstrings.

## Acceptance criteria

- **Merge or remove redundant tests** (list each removed assertion and where it now lives in the commit message):
  - Merge the two-step example dry-run test in `tests/test_runner.py` into the examples test in `tests/test_dag.py`, keeping its unique assertions (agent command line, protected list, check command).
  - Remove `test_repeated_failure_stops_immediately` (`tests/test_runner.py`); it is a subset of `test_self_check_repeated_failure_stops_without_corrupting_passed_upstream`.
  - Remove `HygieneTests.test_duplicate_json_keys_rejected` (`tests/test_workflow.py`), covered by the workflow and agents duplicate-key tests.
  - Remove `test_removed_goblin_return_files`, which only guarded the split from `goblin-return-rpg`.
- **Fix misleading tests:**
  - Rename `test_atomic_state_commits_and_progress_alignment` to describe what it checks, and add an assertion that no temporary files remain in `.ralph/` after passes.
  - Reduce `test_four_invocation_modes_deliver_prompt_and_capture_final_message` to one pass per mode (`limit=1`) while keeping every per-call assertion.
  - In check-queue tests, remove scripted agent writes whose content the queued result ignores, or add a harness note that queued results override file content.
  - Move `test_workflow_rejects_step_level_agent_field` from `tests/test_agents.py` to `tests/test_workflow.py`.
- **Fix brittle hygiene checks:**
  - Widen the vendor-name test to every `ralph/*.py` file (not `ralph/agents.json`, which legitimately names agents).
  - Replace substring matching with word-boundary or path-specific patterns in the Goblin Return reference test (`'evaluation'`, `'story/'`, ...) and the `skills/ralph-loop/SKILL.md` test (`'day'`, `'stage'`, `'roles'`, ...), keeping the same intent.
- Full suite passes; test count may drop only by the removals listed above.

## Review case

Diff `tests/` and confirm every removed assertion is either merged elsewhere or listed as intentionally dropped. Add the word "evaluation" to a docstring in `ralph/workflow.py` and confirm the hygiene test still passes; add `ralph/evaluation/` and confirm it fails.
