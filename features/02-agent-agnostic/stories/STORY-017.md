# STORY-017 · Add standalone tests for multi-agent execution and cross-agent resume

**Implemented** · Depends on: [STORY-015](STORY-015.md), [STORY-016](STORY-016.md) · [Feature 02](../FEATURE.md)

Build complete automated coverage for Feature 02 across agents config validation, all invocation modes, cross-agent resume, progress attribution, and neutral skill hygiene.

## Acceptance criteria

- Add `tests/test_agents.py` covering `STORY-011` and `STORY-016` (schema validation, resolution precedence, placeholder validation, rejecting step-level `agent` in `workflow.json`, and `skills/ralph-loop/SKILL.md` hygiene).
- Update `tests/test_runner.py` to configure stub agents via `agents.json` instead of a hardcoded `codex` parameter, and add tests for `STORY-012` through `STORY-015`:
  - stdin + `{message_file}`, stdin + stdout, `{prompt}` arg + stdout, and `{prompt_file}` + stdout agents
  - unknown agent and missing executable rejection before pass 0
  - `agent` field in `.ralph/state.json`, `agent <name>` in `.ralph/progress.md`, and `--dry-run --agent <name>`
  - cross-agent resume after `--limit 1`, after `repeated` stop, and refusal on `complete` or remaining `blocked.json`
- Add `tests.test_agents` to `ralph/requirements.json`.
- Both `python3 -B -m unittest discover -v` and `python3 -B ralph/check.py` pass with zero errors and leave no `.ralph/` inside `jochi-loop`.

## Review case

Run `python3 -B -m unittest discover -v` and `python3 -B ralph/check.py` and confirm all tests pass.
