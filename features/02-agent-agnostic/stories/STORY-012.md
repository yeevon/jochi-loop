# STORY-012 · Select agent via `--agent` and validate executable before pass 0

**Implemented** · Depends on: [STORY-011](STORY-011.md) · [Feature 02](../FEATURE.md)

Allow choosing one agent for an entire run from the command line and verify both the agent configuration and its executable before creating a branch or starting pass 0.

## Acceptance criteria

- Add `--agent NAME` and `--agents PATH` CLI flags to `ralph/runner.py` (and update the usage comment in `tools/ralph`).
- Replace the hardcoded `codex=` constructor argument on `Runner` with `agent=None` and `agents=None` (path to agents config).
- Select the active agent as follows:
  - Fresh run: use `--agent` if provided, else `default_agent` from the loaded agents config.
  - Resumed run (`--resume`): use `--agent` if provided; otherwise fall back to the `agent` recorded in `.ralph/state.json` (if still present in config), else `default_agent`.
- Before pass 0 (and before switching/creating a git branch), validate:
  - The chosen agent name exists in `agents` (else raise `Stop` listing available agents).
  - The agent's executable (`command[0]`) exists and is executable (using `shutil.which` for bare names, or path check for paths with `/`); else raise `Stop`.
- Runner code never hardcodes any specific agent name or CLI flags.

## Review case

Unit/stub tests verify unknown `--agent` raises `Stop` before branch creation, a configured agent pointing to a nonexistent binary raises `Stop` before pass 0, and omitting `--agent` falls back to `default_agent`.
