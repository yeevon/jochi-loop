# WATCH-013 · Agent-generated check script reliability

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Can an agent reliably generate effective check scripts? Check scripts the agent writes may be vacuous, flaky, or wrong, so passes mean little.

## Condition to address

Answer through real runs, not unit tests. Act only if: real runs where a generated check passes on broken work or fails on correct work.

## Potential fix (if triggered)

Measure on real projects; consider a review step or a template for generated checks.
