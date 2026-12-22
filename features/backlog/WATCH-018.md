# WATCH-018 · Concurrent execution efficiency

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Does concurrent execution deliver meaningful efficiency gains? Concurrent batches add isolation overhead and quota use, and may not be faster or cheaper than sequential runs.

## Condition to address

Answer through real runs, not unit tests. Act only if: measured runs where concurrent wall time or cost is no better than sequential.

## Potential fix (if triggered)

Benchmark concurrent versus sequential on the same workflow before investing further.
