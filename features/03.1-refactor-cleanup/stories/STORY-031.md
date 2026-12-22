# STORY-031 · Add root `AGENTS.md`, agent pointer files, and dev-skill hygiene test

**Implemented** · Phase A · Depends on: [STORY-028](STORY-028.md), [STORY-030](STORY-030.md) · [Feature 03.1](../FEATURE.md)

Give every agent working on `jochi-loop` one entry point for project standards and the maintainer skills, and protect the skills' format and neutrality with a test.

## Acceptance criteria

- Add a concise root `AGENTS.md` covering:
  - project purpose and the domain-agnostic boundary (contract with target repos is only `workflow.json` and agent config);
  - code standards: stdlib only, single-quoted strings, strict JSON (`loads_json`/`load_json`, duplicate keys rejected), atomic state writes, `Stop` for user-facing errors, no silent catches;
  - neutrality rules for `ralph/` and `skills/ralph-loop/`; never create `.agents/`;
  - workflow rules: feature/story/bug docs in `features/`, build for the current story only, watchlist trigger policy, every run test and real run audits `ralph <run_id> ` commits;
  - verification commands (`unittest discover`, `ralph/check.py` normal and `-O`, `dev/coverage.py`);
  - a table pointing to `dev/skills/testing`, `dev/skills/refactoring`, and `dev/skills/review` with when to use each.
- Add thin pointer files for tools that read their own filename (for example `CLAUDE.md` and `GEMINI.md` containing only an import/reference to `AGENTS.md`), verifying each tool's import syntax before relying on it.
- Add a hygiene test (in `tests/test_agents.py`) asserting each `dev/skills/*/SKILL.md` has frontmatter with exactly `name` (matching its folder) and `description`, and contains no vendor names (`codex`, `claude`, `gemini`).
- Confirm `.agents/` still does not exist and the full suite passes.

## Review case

Open `AGENTS.md` cold and confirm an agent could find the standards, verification commands, and the right skill for Phase B and Phase C work. Run the suite and confirm the new hygiene test passes and fails if a skill's `name` is changed.
