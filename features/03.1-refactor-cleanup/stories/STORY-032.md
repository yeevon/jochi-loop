# STORY-032 · Consolidate stub-agent harness into `tests/harness.py` with unconditional commit audit

**Implemented** · Phase B · Depends on: [STORY-031](STORY-031.md) · [Feature 03.1](../FEATURE.md)

Replace the duplicated `Harness` (`tests/test_runner.py`) and `DagHarness` (`tests/test_dag.py`) with one shared harness before any new tests are written, so every gap test in Phase B uses the same audited setup.

## Acceptance criteria

- Add `tests/harness.py` exporting `REPO_ROOT`, `TOOLS_RALPH`, `STUB`, `CHECK_SCRIPT`, `two_step_workflow()`, `diamond_workflow(reverse_declared=False)`, and a `RepoHarness` that:
  - creates a disposable target git repo from a given workflow, prompts, check script, and the four stub agent modes (`stdin_file`, `stdin_stdout`, `arg_stdout`, `file_stdout`), with configurable `default_params` (`['item=alpha']` or `['topic=lantern']`);
  - tracks `base_sha` and per-run bases (`run_bases[run_id]`) so multiple runs in one repo (`run-001`, `run-002`) audit correctly;
  - audits every `run()` **unconditionally**: exactly `state['passes']` commits from the run base to the run branch start with `ralph <run_id> `, allowing named `manual_subjects`, raising `AssertionError` (no bare `assert`, no `testcase` argument);
  - provides `cli(*args)` for `tools/ralph` subprocess runs that applies the same audit when a run happened;
  - provides `calls()`, `called_steps()`, `state()`, `subjects()`, `dry_run()`, `script()`, `set_checks()`, `env()`, `runner()`.
- Delete the unused `DagHarness.run(audit_full_branch=False)` / `expected_passes` path.
- Refactor `tests/test_runner.py` and `tests/test_dag.py` to use `tests/harness.py`; `tests/test_dag.py` no longer imports from `tests/test_runner.py`.
- Audit the CLI run test (`test_cli_wrapper_runs_and_resumes_across_agents_in_external_target_repository`), which audits no commits today.
- Zero dropped test cases or weakened assertions in this story (removals happen in STORY-033).

## Review case

Run `python3 -B -m unittest discover -v` and `python3 -O -B ralph/check.py`: same 63 tests pass. Temporarily add a non-runner commit inside a harness run and confirm the audit fails in both test modules and in the CLI test.
