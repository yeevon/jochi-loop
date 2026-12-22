# WATCH-017 · Fresh-session continuity

**Watching** · Origin: evaluation question that automated tests cannot measure · [Backlog index](README.md)

## What to watch for

Can fresh agent sessions maintain continuity across complex tasks? Each pass starts a fresh session, so context and decisions from earlier passes may be lost on long or complex tasks.

## Condition to address

Answer through real runs, not unit tests. Act only if: real runs where a later pass contradicts or redoes earlier work because it lacked context.

## Potential fix (if triggered)

Improve what state and notes carry between sessions.
