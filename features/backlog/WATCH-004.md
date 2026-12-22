# WATCH-004 · Coarse `failure_id` granularity (`(owner, check)`) in ping-pong guard

**Watching** · Origin: [STORY-022](../03-dag-retrigger/stories/STORY-022.md), `ralph/runner.py:43-49` · [Backlog index](README.md)

## What to watch for

`failure_id()` hashes `(owner, check)` when `check` is present and `(owner, reason)` only when `check` is omitted. The cross-step ping-pong guard inherits this granularity, pushing per-item specificity onto check authors (for example, requiring the story extractor's reviewer check to emit item-level IDs in `check`/`id` rather than a coarse category like `"citation"`).

## Condition to address

Only address if real runs hit false-positive `repeated` stops when a downstream reviewer reports a genuinely different defect under the same `(owner, check)` pair.

## Potential fix (if triggered)

Add optional item-level identity fields (e.g., `item` / `target`) to the finding schema and `failure_id()`, or standardize item-level check IDs in downstream check contracts while preserving wording-insensitive repeat detection for single-check retries.
