# Watchlist Backlog

Known edge cases, design trade-offs, and potential risks identified during story review.

> **Trigger policy:** Do **not** proactively implement or refactor for any item in this folder. Only address an item if real runs or tests demonstrate an actual bug or failure caused by it.

| ID | Item | Origin | Status |
| --- | --- | --- | --- |
| [WATCH-001 · Stale findings in `Y.findings` after a `check contract` halt](WATCH-001.md) | Resume prompt may show human-only check-contract error | Feature 03 (`STORY-021`) | Watching |
| [WATCH-002 · Crashing check scripts still burn a retry pass (`check-output`)](WATCH-002.md) | Non-JSON/empty check exit retries instead of halting immediately | Feature 01 / 03 (`ralph/runner.py`) | Watching |
| [WATCH-003 · Upstream findings dropped and owner validation skipped on tainted passes](WATCH-003.md) | `paths` / invalid-`blocked.json` pass discards check's upstream findings | Feature 03 (`STORY-021`) | Watching |
| [WATCH-004 · Coarse `failure_id` granularity (`(owner, check)`) in ping-pong guard](WATCH-004.md) | Distinct defects sharing `(owner, check)` can trigger premature `repeated` stop | Feature 01 / 03 (`STORY-022`) | Watching |
| [WATCH-005 · Rogue agent `git commit` can silently bypass `git status` path enforcement](WATCH-005.md) | Agent committing during a pass hides edits from `git status`; require manual `git log` check on real runs | All real test runs | Watching |
| [WATCH-006 · `--resume` loads state from the checked-out branch, not the run branch](WATCH-006.md) | Resuming from a branch with diverged `state.json` overwrites the run branch's state | Feature 03.1 (`STORY-038`) | Watching |
| [WATCH-007 · An interrupted or failing concurrent batch waits for in-flight agent sessions](WATCH-007.md) | Interrupt or worker error waits up to `--timeout` for sibling sessions, spending quota | Feature 04 (`STORY-049`) | Watching |
| [WATCH-008 · An agent that deletes the run branch during a concurrent batch crashes the runner](WATCH-008.md) | Restoring the main tree fails with a raw git error and strands the repo on the agent's branch | Feature 04 (BUG-016 review) | Watching |
| [WATCH-009 · The `main tree modified` notice omits files changed by an agent's stray commits](WATCH-009.md) | Notice names commit subjects only; protected edits made through a commit are not flagged | Feature 04 (BUG-016 review) | Watching |
| [WATCH-010 · Protected Unicode filename deletion](WATCH-010.md) | A protected file with a Unicode name may be deleted; violates the no-data-loss guarantee | External review | Watching |
| [WATCH-011 · Check-command side effects](WATCH-011.md) | Test suites and build tools may create or modify files; check contract undecided | External review | Watching |
| [WATCH-012 · Agent-generated commits](WATCH-012.md) | Agents commit during passes; existing commit audit mitigates, runtime fix not urgent | External review | Watching |
| [WATCH-013 · Agent-generated check script reliability](WATCH-013.md) | Can an agent reliably generate effective check scripts? | Evaluation question | Watching |
| [WATCH-014 · Check comprehensiveness versus restrictiveness](WATCH-014.md) | Are checks sufficiently comprehensive without being overly restrictive? | Evaluation question | Watching |
| [WATCH-015 · Failure feedback context](WATCH-015.md) | Does failure feedback provide enough context for meaningful corrections? | Evaluation question | Watching |
| [WATCH-016 · Upstream retrigger value versus rework](WATCH-016.md) | Does upstream retriggering improve results without excessive rework? | Evaluation question | Watching |
| [WATCH-017 · Fresh-session continuity](WATCH-017.md) | Can fresh agent sessions maintain continuity across complex tasks? | Evaluation question | Watching |
| [WATCH-018 · Concurrent execution efficiency](WATCH-018.md) | Does concurrent execution deliver meaningful efficiency gains? | Evaluation question | Watching |
| [WATCH-019 · Comparison with a conventional Ralph loop](WATCH-019.md) | Does Jochi Loop improve outcomes compared with a conventional Ralph loop? | Evaluation question | Watching |
