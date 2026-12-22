# STORY-027 · Add stdlib coverage tool `dev/coverage.py` with baseline save and compare

**Implemented** · Phase A · Depends on: None · [Feature 03.1](../FEATURE.md)

Add a maintainer-only coverage tool built on the standard library `trace` module so Phase B can measure gaps and Phase C can prove the refactor did not reduce coverage, without adding any dependency.

## Acceptance criteria

- Add `dev/coverage.py` (stdlib only) that runs the `unittest` suite under `trace` with the interpreter prefix ignored and reports, for every `ralph/*.py` module:
  - executed vs. never-executed line counts and percentage;
  - the never-executed line numbers (or ranges).
- Write all `trace` output to a temporary directory and leave no files in `jochi-loop` (no `.cover` files, no `.ralph/`).
- Support `--save PATH` (write per-module results as JSON) and `--compare PATH` (exit non-zero if any module's percentage drops or a previously executed line range becomes unexecuted, printing the regressions).
- Print a short note that code run in subprocesses (for example `main()` via `tools/ralph`) is not traced and appears uncovered.
- Keep `dev/` outside `ralph/` so hygiene tests and the product package are unaffected.

## Review case

Run `python3 -B dev/coverage.py` and confirm the report matches a manual `python3 -m trace --count --missing` run (runner ~83%, workflow ~88%, agents ~95% at `9612747`). Run `--save` then `--compare` against the same file and confirm exit 0; edit the saved JSON to a higher percentage and confirm `--compare` exits non-zero. Confirm `git status` is clean afterwards.
