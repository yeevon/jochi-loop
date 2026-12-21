# STORY-011 · Load and validate declarative agents configuration (`agents.json`)

**Implemented** · Depends on: None · [Feature 02](../FEATURE.md)

Add a declarative agents configuration loader and ship a default `ralph/agents.json` so agent commands, working directories, and model/effort flags live in configuration rather than runner code or `workflow.json`.

## Acceptance criteria

- Add `ralph/agents.py` to load and validate an agents JSON file using the duplicate-key-rejecting `load_json` helper.
- Resolve the agents config file in order:
  1. Explicit `--agents PATH` when provided
  2. `<target-repo>/agents.json` if present
  3. Bundled `ralph/agents.json` inside `jochi-loop`
- Validate the agents config schema and raise `Stop` before pass 0 on error:
  - `agents`: required non-empty object mapping valid agent names to entry objects
  - `default_agent`: required string matching a key in `agents`
  - Each entry has required non-empty `command` (list of non-empty strings) and optional `cwd` string (default `"{workdir}"`)
  - Only allow placeholders `{workdir}`, `{prompt}`, `{prompt_file}`, and `{message_file}` inside `command` and `cwd`; reject unknown or malformed placeholders
- Ship a bundled `ralph/agents.json` defining `codex`, `claude`, and `gemini` (verified against their current CLI flags) with `default_agent: "codex"`.
- Update `ralph/workflow.py` to reject any step-level `agent` field in `workflow.json` with a clear `Stop` error (steps never name an agent).

## Review case

Unit tests load valid and invalid `agents.json` files (missing file, bad JSON, duplicate keys, missing `default_agent`, empty `command`, unknown placeholder), test config resolution precedence, and confirm `workflow.json` rejects a step with an `agent` key.
