# WATCH-005 · Rogue agent `git commit` can silently bypass `git status` path enforcement

**Watching** · Origin: Real-run manual audit requirement · [Backlog index](README.md)

## What to watch for

`Runner.enforce_paths()` inspects `git status --porcelain` against `HEAD`. If a real agent disobeys prompt instructions and runs `git commit` during a pass, `HEAD` advances and `git status` appears clean—potentially hiding unauthorized or protected-file edits as a silent failure.

## Manual check (required on all real test runs)

After every real agent test run, inspect `git log --format=%s <base>..HEAD` on the `ralph/<run_id>` branch and verify that **every** commit since the branch base starts with `ralph <run_id> ` (matching the number of recorded passes) and that zero non-runner commits exist.

## Concurrent mode

With `--max-workers` above 1, this case is tracked as [BUG-016](../04-concurrent-isolation/bugs/BUG-016.md), where checking `HEAD` against the batch's base commit is cheap and exact. This item still covers single-tree runs.

## Condition to address

Only automate in the runner if real runs show an agent committing on its own (or otherwise advancing `HEAD` during a pass).

## Potential fix (if triggered)

Compare `git rev-parse HEAD` before and after `invoke()` (comparing changed files against the pre-pass `base` commit SHA rather than current `HEAD`, and halting/reverting to `base` if `HEAD` moved during a pass).
