# STORY-038 · Save coverage baseline, document remaining gaps, and file WATCH-006

**Implemented** · Phase B · Depends on: [STORY-034](STORY-034.md), [STORY-035](STORY-035.md), [STORY-036](STORY-036.md), [STORY-037](STORY-037.md) · [Feature 03.1](../FEATURE.md)

Close Phase B by freezing the coverage baseline Phase C must not regress, explaining every line still unexecuted, and recording the one resume edge case found during analysis.

## Acceptance criteria

- Run `python3 -B dev/coverage.py --save dev/coverage-baseline.json` on `main` and commit the baseline.
- Add a short "Remaining uncovered lines" section to this feature's FEATURE.md (or a note in `dev/coverage-baseline.json`) listing each still-unexecuted range in `ralph/` with a reason, expected to be limited to:
  - `main()` and `__main__` (exercised only through `tools/ralph` subprocesses, which `trace` cannot see);
  - the bundled-agents-missing error in `ralph/agents.py`;
  - the lazy `_prepare_agent` call in `Runner.invoke()`, which no public entry point reaches (`start()` and `dry_run()` always set `agent_entry`), marked for removal in STORY-043;
  - the `run()` pass-limit check, unreachable because `start()` raises first on resume and a fresh run starts at 0 passes, marked for removal in STORY-043.
- Add `features/backlog/WATCH-006.md` and a row in `features/backlog/README.md`: `--resume` loads `.ralph/state.json` from the branch checked out before switching to `ralph/<run_id>`, then saves that copy onto the run branch; resuming from a branch whose state has diverged overwrites the run branch's state. Trigger policy applies (watch only).
- Confirm every Phase B gap in STORY-034 through STORY-037 is covered or listed above, every `BUG-NNN` raised in Phase B is fixed on `main`, and the full suite passes normally and under `-O`.

## Review case

Run `python3 -B dev/coverage.py --compare dev/coverage-baseline.json` (exit 0) and read the remaining-gaps list against the report: every unexecuted range has a reason.
