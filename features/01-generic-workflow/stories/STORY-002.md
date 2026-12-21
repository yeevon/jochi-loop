# STORY-002 · Load and validate workflow.json

**Implemented** · Depends on: [STORY-001](STORY-001.md) · [Feature 01](../FEATURE.md)

Introduce a workflow loader that reads a declarative `workflow.json` file and validates its structure before any agent pass starts.

## Acceptance criteria

- Add a loader (for example `ralph/workflow.py`) that reads a JSON workflow file (default `workflow.json` in the repository root, overridable via `--workflow PATH`).
- Validate top-level fields:
  - `parameters`: optional list of unique valid parameter names (default `[]`).
  - `protected`: optional list of path glob strings (default `[]`).
  - `steps`: required non-empty list of step objects.
- Validate each step has:
  - unique non-empty string `id`
  - non-empty string `prompt` (path to the step's markdown instructions)
  - non-empty list of path glob strings `writes`
  - non-empty string `check` (shell command)
- Allow optional step fields such as `after` without failing validation so workflows remain forward-compatible with Feature 03.
- Raise `Stop` with a clear message before pass 0 if `workflow.json` is missing, invalid JSON, has duplicate keys, or fails schema validation.

## Review case

Unit tests load a valid `workflow.json`, a missing file, malformed JSON, duplicate step IDs, and a step missing `check` or `writes`, verifying each invalid case raises `Stop` with a clear message.
