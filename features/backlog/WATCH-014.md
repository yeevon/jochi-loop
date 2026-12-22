# WATCH-014 · Check comprehensiveness versus restrictiveness

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Are checks sufficiently comprehensive without being overly restrictive? Checks that are too loose let defects through; checks that are too strict block valid work and burn retries.

## Condition to address

Answer through real runs, not unit tests. Act only if: real runs that either ship a defect a check should have caught or halt on a check rejecting valid work.

## Potential fix (if triggered)

Tune check guidance in the setup guide after seeing real examples.
