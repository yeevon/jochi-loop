# WATCH-001 · Stale findings in `Y.findings` after a `check contract` halt

**Watching** · Origin: [STORY-021](../03-dag-retrigger/stories/STORY-021.md) · [Backlog index](README.md)

## What to watch for

`STORY-021` stores invalid-`owner` check-contract diagnostics in `Y.findings` when halting the run with `stop_reason = 'check contract'`. After a human fixes the protected check script and runs `--resume`, the resumed agent for step `Y` will see those stale check-contract findings in its prompt even though the agent cannot edit protected checks.

## Condition to address

Only address if real runs or tests show that stale `check contract` findings on `--resume` confuse the resumed agent or cause a failure.

## Potential fix (if triggered)

Clear check-contract findings from `Y.findings` when resuming from `stop_reason == 'check contract'` (or store contract-halt diagnostics separately from agent-facing `findings`).
