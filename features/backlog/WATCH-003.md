# WATCH-003 · Upstream findings dropped and owner validation skipped on tainted passes

**Watching** · Origin: [STORY-021](../03-dag-retrigger/stories/STORY-021.md) · [Backlog index](README.md)

## What to watch for

On a tainted pass where active step `Y` violates writable paths (`paths` finding) or writes an invalid `blocked.json`, upstream findings returned by `run_check(Y)` are discarded and `owner` validation is skipped. The design assumes the next clean pass of `Y` will re-emit those findings once `Y` fixes its own pass violation.

## Condition to address

Only address if real runs or tests show discarded upstream findings or skipped owner validation on tainted passes causing missed retriggers, hidden check-contract bugs, or confusing diagnostics.

## Potential fix (if triggered)

Log discarded upstream findings explicitly in progress/output logs, run owner validation even on tainted passes (halting on invalid owners while still skipping upstream retriggering), or skip `run_check(Y)` entirely on tainted passes so the behavior is completely explicit.
