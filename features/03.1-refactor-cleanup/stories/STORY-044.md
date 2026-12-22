# STORY-044 · Add root `README.md`, module docstrings, and fix CLI usage drift

**Implemented** · Phase C · Depends on: [STORY-043](STORY-043.md) · [Feature 03.1](../FEATURE.md)

Document `jochi-loop` for users of the runner and for maintainers, now that module boundaries are final.

## Acceptance criteria

- Add a concise, domain-agnostic root `README.md` covering:
  - purpose and boundaries (generic, agent-agnostic runner; target repo owns `.ralph/`);
  - CLI usage for every `tools/ralph` flag (`--workflow`, `--param`, `--agent`, `--agents`, `--resume`, `--dry-run`, `--limit`, `--timeout`) and exit codes;
  - `workflow.json` schema (`parameters`, `protected`, `steps`, `after`, `writes`, `check`), topological execution, and cross-step retrigger semantics;
  - `agents.json` schema, resolution precedence (`--agents` → `<repo>/agents.json` → `ralph/agents.json`), and placeholders (`{workdir}`, `{prompt}`, `{prompt_file}`, `{message_file}`);
  - check command and findings contract (`owner`, `check`/`id`, `reason`, exit code authority, upstream owner validation, `check contract` halt, `blocked.json`);
  - `.ralph/` layout and the bundled examples;
  - running tests and coverage, with a pointer to `AGENTS.md` for maintainers.
- Add accurate module docstrings to every `ralph/*.py` and concise docstrings on public functions explaining contracts and "why"; no line-by-line comments. Avoid the hygiene-test forbidden terms (word-boundary matching after STORY-033).
- Add `--timeout` to the usage comment in `tools/ralph`.

## Review case

Read `README.md` cold and confirm a new user could write a workflow, a check, and an agent entry from it alone. Run the full suite to confirm hygiene tests still pass with the new docstrings.
