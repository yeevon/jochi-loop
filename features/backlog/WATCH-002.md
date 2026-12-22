# WATCH-002 · Crashing check scripts still burn a retry pass (`check-output`)

**Watching** · Origin: [STORY-021](../03-dag-retrigger/stories/STORY-021.md), `ralph/runner.py:349` · [Backlog index](README.md)

## What to watch for

The immediate `stop_reason = 'check contract'` halt in `STORY-021` covers invalid `owner` values only. A check script that crashes with empty or non-JSON stdout still becomes a retryable `check-output` finding (`ralph/runner.py:_parse_check_findings`), burning an extra pass before stopping on `repeated`. While defensible when malformed agent output crashes a naive check, a broken check script itself behaves similarly to the r13 failure mode.

## Condition to address

Only address if real runs show crashing check scripts burning passes unnecessarily or masking broken check scripts as repeated agent failures.

## Potential fix (if triggered)

Halt immediately on `check-output` contract errors (or distinguish script tracebacks/crashes from fixable agent output) with an explicit stop reason.
