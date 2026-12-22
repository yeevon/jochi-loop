# Feature 03.1 · Maintainer skills, gap coverage, and refactor

**Implemented** · Depends on: [Feature 03](../03-dag-retrigger/FEATURE.md) · [Feature index](../README.md)

As a maintainer, I want `jochi-loop` to have written engineering standards, a test suite that actually exercises every guard, and clean module boundaries, so Feature 04's concurrent isolated worktrees are built on code that is safe to change.

## Context

After Features 01–03, [ralph/runner.py](../../ralph/runner.py) has grown to ~1,015 lines (`one_pass()` alone is ~180 lines with 6 levels of nesting), mixing git/workspace operations, path enforcement, blocker inspection, external check parsing, DAG state validation and transitions, prompt rendering, and CLI parsing in one class hardwired to `self.root`. Feature 04 needs these pieces parameterized by `workdir`.

A stdlib `trace` run at `9612747` shows the refactor cannot yet be verified safely:

- `runner.py` line coverage is 83% (`workflow.py` 88%, `agents.py` 95%). 134 runner lines never execute, including guards the refactor will move: rename/copy parsing in `changed()`, staged/directory branches in `revert()`, the post-switch `blocked.json` resume guard, repeated-failure stops on tainted passes, the finding `id` alias, every malformed-findings branch except non-JSON text, agent and check timeouts, and most state-file validation errors.
- The planned parity check ("`main`'s unmodified tests pass against the refactored package") cannot detect regressions in code no test executes.
- `tests/test_runner.py` and `tests/test_dag.py` duplicate ~100 lines of harness; `DagHarness` audits commits only when passed a `testcase`; the CLI run test audits no commits; several tests are redundant or misnamed; hygiene tests use brittle substring matching (`'evaluation'`, `'day'`, `'stage'`) and the vendor-neutrality test scans only `ralph/runner.py`.
- The repo has no `AGENTS.md`, no written refactor/testing/review standards, and no coverage tooling. Generic skills elsewhere on the machine (TypeScript-oriented) add little beyond what this plan already specifies.

The feature is therefore delivered in three phases, in order. Each phase must be complete before the next starts.

## Phase A · Maintainer skills and standards

Docs and maintainer tooling only. No changes to `ralph/` behavior. Committed on `main`.

- Add a stdlib-only coverage tool (`dev/coverage.py`) that can save and compare a baseline.
- Add agent-neutral maintainer skills tracked in `dev/skills/<name>/SKILL.md` (testing, refactoring, review), written for this repo's Python/`unittest`/stdlib conventions.
- Add a root `AGENTS.md` with project standards and verification commands, thin tool-specific pointer files, and a hygiene test for `dev/skills/`.
- Keep `dev/skills/` separate from `skills/ralph-loop/` (the product skill used by target repos) and never create `.agents/` (asserted by `tests/test_agents.py`).

## Phase B · Gap coverage

Tests only, on `main`. Characterization tests pin **current** behavior. If a new test exposes a real defect, record it as a `BUG-NNN` under this feature and fix it on `main` before Phase C (the only allowed behavior change in this feature).

- Consolidate the duplicated harness into `tests/harness.py` with unconditional commit auditing first, so all new tests use one harness.
- Remove redundant/misleading tests and fix brittle hygiene checks, accounting for every removed assertion.
- Add characterization tests for path enforcement and globs, the check-output contract and timeouts, blocker and stop rules, and resume/state validation.
- Save the coverage baseline and record any remaining uncovered lines with a reason.

## Phase C · Refactor

On a dedicated `refactor/03.1-cleanup` branch cut from `main` after Phase B. Strictly behavior-preserving.

- Extract `ralph/workspace.py`, `ralph/checks.py`, and `ralph/state.py` along Feature 04 seams with an acyclic import graph (`workflow` ← `agents`, `workspace`, `checks`; `checks` ← `state`; all ← `runner`).
- Call extracted functions directly from `Runner`; keep only the surface existing tests use (`Runner`, `Stop`, `failure_id`, `start`, `one_pass`, `run`, `dry_run`, `ready_steps`, `next_ready_step`, `prompt`, `_prepare_config`, `.state`, `.workflow`). No delegate wrappers that a later story deletes.
- Each extraction adds a direct unit-test module and registers it in `ralph/requirements.json`.
- Remove dead and duplicate logic only where Phase B tests prove it is dead or duplicate.
- Add root `README.md` and module docstrings; verify parity, coverage, and a real diamond run before merging.

## Out of scope

- New CLI flags, schema changes, or user-visible behavior changes (except `BUG-NNN` fixes raised in Phase B).
- Proactive fixes for `features/backlog/WATCH-*` items, including any new WATCH item filed here.
- Speculative abstractions, plugin frameworks, or ABC hierarchies.
- Concurrent execution or temporary worktree management (Feature 04).

## Exit criteria

- **Phase A:** `dev/coverage.py`, `dev/skills/{testing,refactoring,review}/SKILL.md`, and `AGENTS.md` exist; the dev-skill hygiene test passes; no `.agents/` directory; full suite passes.
- **Phase B:** every gap listed in the Phase B stories has a passing test or a recorded reason; every run test (including CLI runs) audits `ralph <run_id> ...` commits unconditionally; coverage baseline saved in `dev/coverage-baseline.json` with `runner.py` uncovered lines limited to documented exceptions; any `BUG-NNN` found is fixed on `main`.
- **Phase C:** all refactor commits live on `refactor/03.1-cleanup`; `main`'s test suite (as of end of Phase B, run unmodified from a temporary worktree) passes against the refactored `ralph/`; matching `--dry-run` output, `.ralph/state.json`, `.ralph/progress.md` format, and commit subjects between `main` and the branch on identical stub runs; `dev/coverage.py --compare dev/coverage-baseline.json` reports no drop; full `git diff main...HEAD` audit per `dev/skills/review/SKILL.md` finds no removed guard, stop rule, validation, or CLI flag.
- **All phases:** `python3 -B -m unittest discover -v`, `python3 -B ralph/check.py`, and `python3 -O -B ralph/check.py` pass and leave no `.ralph/` directory in `jochi-loop`; verified on a clean real smoke run of `examples/diamond/` with manual git-log audit confirming every commit on `ralph/<run_id>` starts with `ralph <run_id> `.

## Stories

### Phase A · Maintainer skills and standards

| Story | Depends on |
| --- | --- |
| [STORY-027 · Add stdlib coverage tool `dev/coverage.py` with baseline save and compare](stories/STORY-027.md) | None |
| [STORY-028 · Add `dev/skills/testing/SKILL.md` for jochi-loop test conventions](stories/STORY-028.md) | STORY-027 |
| [STORY-029 · Add `dev/skills/refactoring/SKILL.md` for behavior-preserving refactors](stories/STORY-029.md) | STORY-027 |
| [STORY-030 · Add `dev/skills/review/SKILL.md` with the guard-inventory diff audit](stories/STORY-030.md) | STORY-029 |
| [STORY-031 · Add root `AGENTS.md`, agent pointer files, and dev-skill hygiene test](stories/STORY-031.md) | STORY-028, STORY-030 |

### Phase B · Gap coverage

| Story | Depends on |
| --- | --- |
| [STORY-032 · Consolidate stub-agent harness into `tests/harness.py` with unconditional commit audit](stories/STORY-032.md) | STORY-031 |
| [STORY-033 · Remove redundant tests and fix brittle hygiene checks](stories/STORY-033.md) | STORY-032 |
| [STORY-034 · Characterize path enforcement: renames, staged and deleted files, directories, and globs](stories/STORY-034.md) | STORY-033 |
| [STORY-035 · Characterize the check-output contract, agent message capture, and timeouts](stories/STORY-035.md) | STORY-033 |
| [STORY-036 · Characterize blocker validation and stop rules](stories/STORY-036.md) | STORY-033 |
| [STORY-037 · Characterize resume guards and state-file validation](stories/STORY-037.md) | STORY-036 |
| [STORY-038 · Save coverage baseline, document remaining gaps, and file WATCH-006](stories/STORY-038.md) | STORY-034, STORY-035, STORY-036, STORY-037 |

### Phase C · Refactor

| Story | Depends on |
| --- | --- |
| [STORY-039 · Extract `ralph/workspace.py` for workdir-parameterized git and path enforcement](stories/STORY-039.md) | STORY-038 |
| [STORY-040 · Extract `ralph/checks.py` for check execution, finding parsing, and owner validation](stories/STORY-040.md) | STORY-038 |
| [STORY-041 · Extract state persistence and validation into `ralph/state.py`](stories/STORY-041.md) | STORY-040 |
| [STORY-042 · Extract pure pass-outcome transitions into `ralph/state.py` and flatten `one_pass()`](stories/STORY-042.md) | STORY-039, STORY-041 |
| [STORY-043 · Remove dead and duplicate guards in `ralph/runner.py`](stories/STORY-043.md) | STORY-042 |
| [STORY-044 · Add root `README.md`, module docstrings, and fix CLI usage drift](stories/STORY-044.md) | STORY-043 |
| [STORY-045 · Verify refactor parity, run real diamond smoke test, and merge](stories/STORY-045.md) | STORY-044 |

## Remaining uncovered lines (Phase B baseline)

Recorded from `python3 -B dev/coverage.py --save dev/coverage-baseline.json` at the end of Phase B (line numbers are for `ralph/runner.py` before Phase C):

| Lines | Reason |
| --- | --- |
| `runner.py` 980-1015 (`main()`, `__main__`) | Exercised only through `tools/ralph` subprocesses, which `trace` cannot see. |
| `runner.py` 438 (lazy `_prepare_agent` in `invoke()`) | No public entry point reaches it: `start()` and `dry_run()` always set `agent_entry`. Remove in STORY-043. |
| `runner.py` 924-926 (pass-limit check in `run()`) | Unreachable: `start()` raises first on resume and a fresh run starts at 0 passes. Remove in STORY-043. |
| `runner.py` 279 (non-object root in `_validate_steps_state`) | Duplicate of the guard in `_validate_resumable`, which always runs first. Remove in STORY-043. |
| `check.py` (whole module) | Run as a script by the gate command, not imported by tests. |

Pinned behavior worth a human decision (not filed as bugs): a valid `blocked.json` committed before a fresh run still costs one agent pass before the run stops `blocked` (`BlockerAndStopRuleTests`).

## Merge notes (STORY-045)

Verified on `refactor/03.1-cleanup` against `main` at the end of Phase B (`dc6a23c`):

- **Unmodified-suite parity:** in a temporary `git worktree` of `main` with only `ralph/` replaced by the branch's, `main`'s 107 tests pass unmodified.
- **Output parity:** identical stub scenarios on `main` and the branch produced byte-identical normalized results (stdout lines, `--dry-run` and `--resume --dry-run` text, `.ralph/state.json`, `progress.md` lines without timestamps/SHAs, pass messages, commit subjects, CLI exit codes and stderr) for: two-step dry run, resume dry run, diamond retrigger, repeated failure, `check contract`, `blocked.json`, `checks modified`, tainted pass with invalid blocker, and a CLI run/resume/dry-run sequence.
- **Coverage:** `dev/coverage.py --compare dev/coverage-baseline.json` passes; the baseline was re-saved with the new modules. Uncovered lines are `main()`/`__main__` (subprocess only) and `ralph/check.py`.
- **Guard inventory** (`dev/skills/review/SKILL.md`), checked against `git diff main...HEAD -- ralph/`: dirty-tree refusal (`Runner.start`); protected-path halt and full revert (`workspace.enforce_paths`, `.ralph/**` via `RUNNER_PROTECTED`); outside-`writes` revert and `paths` finding, rename originals in `changed_paths`; `blocked.json` validation and both resume refusals (`state.refuse_blocked_resume`, called before and after the branch switch); `check-output` contract, `id` alias, owner validation, `check contract` halt (`checks`, `state.apply_check_result`); repeated-failure stops and resume memory reset (`state`); pass limit before the branch switch (`Runner.start`); workflow/params/agent conflict checks and state validation (`_prepare_config`, `state.validate_steps_state`); per-pass commit subject (`Runner.one_pass`); agent/check timeouts and executable/`cwd` validation; all eight CLI flags (`main()` untouched). No guard was removed. Three dead/duplicate guards were removed with proof (`Runner.run()` pass-limit check, lazy `_prepare_agent` in `invoke()`, and the duplicated `blocked.json` check, now one shared helper). The unreachable non-object-root check in `validate_steps_state` was kept because that function is now public and directly tested.
- **Real-agent diamond run:** `examples/diamond/` copied into a disposable git repo and run with `tools/ralph --param topic=lantern --agent codex --limit 12` from this branch. Completed in 6 passes (exit 0): roster, step_a, step_b, reviewer (finding owned by `step_a`: `peer_tag` mismatch), step_a, reviewer. Only the blamed step re-ran; roster and step_b ran once. `git log --format=%s <base>..ralph/run-001` shows exactly 6 commits, all starting with `ralph run-001 `; each commit touches only its step's `writes` file plus `.ralph/`; `.ralph/state.json` ends `complete` with every step `passed` and no findings; `progress.md` has 6 lines whose bases chain to the previous commit.
- **Automated code review:** a high-effort review of `main...refactor/03.1-cleanup` reported no important findings.
- **Merge:** approved and merged; `main` and `refactor/03.1-cleanup` both point at `5b0bd49`.

## Bugs

*None yet. Defects exposed by Phase B characterization tests are recorded here.*
