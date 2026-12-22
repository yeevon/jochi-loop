# STORY-030 · Add `dev/skills/review/SKILL.md` with the guard-inventory diff audit

**Implemented** · Phase A · Depends on: [STORY-029](STORY-029.md) · [Feature 03.1](../FEATURE.md)

Write an agent-neutral review skill whose core is an explicit inventory of the guards `jochi-loop` must never lose, so STORY-045's `git diff main...HEAD` audit is a checklist rather than a judgment call.

## Acceptance criteria

- Add `dev/skills/review/SKILL.md` with YAML frontmatter containing only `name: review` and a one-line `description`.
- Include a **guard inventory** an agent ticks off against any diff touching `ralph/`:
  - dirty-tree refusal before any run;
  - protected-path halt (`checks modified`) including `.ralph/**`, with full revert;
  - outside-`writes` revert and `paths` finding; rename/copy original paths included in change detection;
  - `blocked.json` validation and revert of invalid blockers; resume refusal while `blocked.json` exists (both before and after the branch switch);
  - check-output contract (`check-output` finding), `id` alias, owner validation and `check contract` halt;
  - repeated-failure stops (self, tainted pass, cross-step ping-pong) and resume memory reset;
  - pass limit checked before any branch switch on resume;
  - workflow/params/agent conflict checks and state-file validation on resume;
  - runner commit per pass with subject `ralph <run_id> <step> pass <n> <outcome>`;
  - agent/check timeouts and executable/`cwd` validation;
  - every CLI flag (`--workflow`, `--param`, `--agent`, `--agents`, `--resume`, `--dry-run`, `--limit`, `--timeout`).
- Include review dimensions: module boundaries and import graph, duplication, stdlib-only, domain/vendor neutrality, docstrings explain "why", tests cover changed paths, coverage compare result.
- Define a short finding format (severity, file:line, problem, impact, fix) and state that the agent should also run any automated code-review command its tooling offers on the same diff.
- No vendor or agent product names in the skill text.

## Review case

Walk the guard inventory against the current `ralph/runner.py` and confirm every item maps to existing code and to at least one test (or a Phase B story that adds one).
