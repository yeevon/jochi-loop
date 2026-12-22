# WATCH-009 · The `main tree modified` notice omits files changed by an agent's stray commits

**Watching** · Origin: BUG-016 fix review (`ralph/runner.py:Runner.refuse_main_tree_edits`) · [Backlog index](README.md)

## What to watch for

When an agent commits in the main repository during a batch, the notice names only the stray commits' subjects, not the files they changed, so a protected edit made through a commit is not flagged as protected. After a branch switch, the "Reverted edits" paths are computed against the agent's branch, not the run branch. The undo itself is correct: the run branch is reset to the batch's base commit, and leftover edits are reverted. Only the message is incomplete.

## Condition to address

Only act if a real `main tree modified` stop leaves the project owner unable to tell what the agent changed.

## Potential fix (if triggered)

Before resetting, collect `git diff --name-only <base> HEAD` plus the uncommitted changes, all relative to the batch's base commit, and list them in one notice with protected paths flagged.
