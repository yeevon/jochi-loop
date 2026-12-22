# WATCH-011 · Check-command side effects

**Watching** · Origin: external review finding (to be triaged) · [Backlog index](README.md)

## What to watch for

Normal test suites and build tools can generate or modify files unintentionally when a check command runs. Whether this violates the intended check contract is undecided.

## Condition to address

Decide first what the check contract is: may a check write files or not? Act only after that decision, or if a real run shows a check's side effects being attributed to an agent or tripping path enforcement.

## Potential fix (if triggered)

Depends on the decision. Options include documenting that checks may write (and ignoring those paths via `.gitignore`), or snapshotting and comparing the tree around the check.
