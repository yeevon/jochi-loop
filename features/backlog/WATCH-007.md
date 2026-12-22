# WATCH-007 · An interrupted or failing concurrent batch waits for in-flight agent sessions

**Watching** · Origin: Feature 04 audit (`STORY-049`, `ralph/runner.py:Runner.dispatch`) · [Backlog index](README.md)

## What to watch for

`Runner.dispatch` runs a batch's sessions inside `with ThreadPoolExecutor(...)`. When the main thread is interrupted (`KeyboardInterrupt`), or one worker raises (for example `Stop` from `create_copy` or a missing agent executable), leaving the `with` block calls `shutdown(wait=True)`. That waits for every other running agent subprocess to finish, for up to `--timeout` (default 3600s), before the copies are removed and the error is raised. Those sibling sessions spend agent quota, and nothing from the batch is saved.

In practice, Ctrl-C in a terminal sends SIGINT to the whole foreground process group, so the agents exit too and the wait is short. The long wait only happens when the signal reaches the runner alone (for example `kill -INT <pid>` or a supervisor that signals one process), or when a worker fails while its siblings keep working.

## Decision (2026-12-21)

Kept as is on purpose: a few extra tokens are an acceptable cost, and failing fast would risk cutting off sibling sessions that were doing useful work. A step that only fails its check is not affected by this item: its siblings are already applied normally. If this is revisited, saving the siblings' finished results is preferred over killing them.

## Condition to address

Only act if real runs show the runner hanging after an interrupt or worker error, or spending noticeable quota on sessions whose results are then thrown away.

## Potential fix (if triggered)

Start each agent in its own process group (`start_new_session=True`) and keep the `Popen` handles, so that on interrupt or worker error the main thread can terminate (then kill after a grace period) the sibling sessions' groups, before `shutdown(wait=True, cancel_futures=True)` and copy cleanup. Add a test that a worker error and a `KeyboardInterrupt` during a long-running sibling return within a short bound and leave no copies behind.
