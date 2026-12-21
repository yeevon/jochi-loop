# STORY-004 · Run external check commands and parse JSON findings

**Implemented** · Depends on: [STORY-003](STORY-003.md) · [Feature 01](../FEATURE.md)

Execute each step's `check` command as an external subprocess and decide pass or failure strictly from its exit code and JSON findings output.

## Acceptance criteria

- After an agent pass finishes, the runner executes the active step's resolved `check` command in the repository root.
- Exit code `0` means the step passed (no findings), regardless of what the agent claimed in its final message.
- Non-zero exit code parses stdout as a JSON list of finding objects, each containing at least non-empty `owner` and `reason` strings (with an optional `check` identifier string).
- Update `failure_id(findings)` so it hashes `(owner, check)` when `check` is present and `(owner, reason)` when `check` is omitted, ensuring two different findings from checks that emit only `owner` and `reason` do not falsely collide as a repeated failure.
- If a failing check prints empty output, invalid JSON, or malformed items, the runner does not crash; it records a clear finding owned by the active step explaining the bad check output and includes stderr/stdout context.
- A failing check never advances the runner to the next step.

## Review case

Stub tests run: (1) a check exiting `0`, (2) a check exiting `1` with valid JSON findings, (3) a check exiting `1` with non-JSON stdout, and (4) an agent claiming "All checks pass" while the check exits `1`.
