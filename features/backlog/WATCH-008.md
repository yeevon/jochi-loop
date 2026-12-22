# WATCH-008 · An agent that deletes the run branch during a concurrent batch crashes the runner

**Watching** · Origin: BUG-016 fix review (`ralph/runner.py:Runner.refuse_main_tree_edits`) · [Backlog index](README.md)

## What to watch for

When `HEAD` moved or the branch changed during a batch, `refuse_main_tree_edits` restores the main tree with `git switch -q -f <run branch>`, then `git reset -q --hard <base>`. If an agent switched the main tree to another branch and then deleted `ralph/<run_id>` (`git branch -D`), the switch fails with `git failed: switch -q -f ralph/run-001 fatal: invalid reference`. The runner then stops on that raw git error and leaves the repository on the agent's branch, with the run branch gone. The base commit is not printed, so recovering by hand is hard, and `--resume` cannot switch to the missing branch. Reproduced with a scratch test built on `tests/test_concurrent.py`'s `ConcurrentCase`. The working copies were still cleaned up.

## Condition to address

Only act if a real run shows an agent deleting or renaming the run branch.

## Potential fix (if triggered)

Replace the two commands with `git switch -q -f -C <run branch> <base>`, which recreates or resets the branch at the base commit and switches to it in one step. Add the scratch reproduction as a regression test: the run stops `main tree modified` on `ralph/<run_id>` at the last runner commit, and the commit audit holds.
