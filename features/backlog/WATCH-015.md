# WATCH-015 · Failure feedback context

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Does failure feedback provide enough context for meaningful corrections? The findings fed back to an agent after a failed check may lack the context needed to fix the problem.

## Condition to address

Answer through real runs, not unit tests. Act only if: real runs where the agent repeats the same failure or fixes the wrong thing despite the feedback.

## Potential fix (if triggered)

Enrich findings (command output, file paths, expected versus actual) based on observed failures.
