# STORY-009 · Update CLI wrapper and standalone runner test suite

**Implemented** · Depends on: [STORY-008](STORY-008.md) · [Feature 01](../FEATURE.md)

Make `tools/ralph`, `ralph/check.py`, and `tests/test_runner.py` work cleanly standalone in `jochi-loop` without requiring Goblin Return's `.venv` or test modules.

## Acceptance criteria

- Update `tools/ralph` to add `jochi-loop`'s root to `PYTHONPATH` without changing the caller's working directory (so `tools/ralph` can run workflows inside external target repositories as well as `jochi-loop`), use `.venv/bin/python` if present or fall back to `python3`, and pass all CLI flags through to `python -B -m ralph.runner`.
- Update `ralph/requirements.json` and `ralph/check.py` to list and run only `jochi-loop`'s own tests (`tests.test_runner` and any new unit test modules).
- Rewrite `tests/test_runner.py` to test all Feature 01 stories using disposable git repositories, sample `workflow.json` files, real shell check commands, and a stub agent script.
- Running `python3 -B -m unittest discover -v` and `python3 -B ralph/check.py` both pass with zero skipped or broken Goblin Return tests.

## Review case

Run `python3 -B -m unittest discover -v`, `python3 -B ralph/check.py`, and `tools/ralph --workflow <sample> --param ... --dry-run` from `jochi-loop` and confirm exit code `0`.
