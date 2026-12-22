# WATCH-016 · Upstream retrigger value versus rework

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Does upstream retriggering improve results without excessive rework? Retriggering upstream nodes may fix root causes, or may redo large amounts of finished work for little gain.

## Condition to address

Answer through real runs, not unit tests. Act only if: real runs where retriggers dominate cost or do not change the outcome.

## Potential fix (if triggered)

Compare outcomes and cost with and without retriggering on the same task.
