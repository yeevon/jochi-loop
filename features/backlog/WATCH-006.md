# WATCH-006 · `--resume` copies state from the branch checked out before switching to the run branch

**Watching** · Origin: Feature 03.1 resume analysis (`STORY-037`, `STORY-038`) · [Backlog index](README.md)

## What to watch for

`Runner.start()` with `--resume` loads `.ralph/state.json` from the branch that is checked out **before** it switches to `ralph/<run_id>`, then saves that copy onto the run branch on the next pass. If the checked-out branch holds a state file that has diverged from the run branch's (for example a scratch branch cut earlier, or a hand-edited state), resuming overwrites the run branch's state with the older copy.

## Condition to address

Only act if a real resume from a branch other than `ralph/<run_id>` loses passes or findings, or if users routinely resume from other branches.

## Potential fix (if triggered)

Switch to the run branch first (reading the branch name from the saved state is the chicken-and-egg part), or read `state.json` with `git show ralph/<run_id>:.ralph/state.json`, and refuse to resume when the checked-out copy differs.
