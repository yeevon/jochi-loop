# STORY-016 · Move and rewrite `skills/ralph-loop/SKILL.md` to be agent-agnostic

**Implemented** · Depends on: None · [Feature 02](../FEATURE.md)

Move the `ralph-loop` skill out of `.agents/` into a vendor-neutral `skills/` directory and rewrite it for the generic, agent-agnostic `tools/ralph` runner.

## Acceptance criteria

- Move `.agents/skills/ralph-loop/SKILL.md` to `skills/ralph-loop/SKILL.md` and remove the `.agents/` directory from `jochi-loop`.
- YAML frontmatter contains only `name: ralph-loop` and a concise, domain-neutral `description`.
- Content uses plain markdown with:
  - Zero Goblin Return references (`DAY`, `stage`, `roles`, `evaluation/`, `audit/`, `revision`, `.agents/`).
  - Zero agent-specific tool names, slash commands, or vendor names (`codex`, `claude`, `gemini`).
- Accurately describes one pass of `tools/ralph`: complete only the active step, edit only declared `writes`, never touch `protected` paths or `.ralph/**`, run the step's `check` command, write repo-root `blocked.json` if blocked, and stop.

## Review case

Verify `.agents/` no longer exists in `jochi-loop`, `skills/ralph-loop/SKILL.md` exists, and automated hygiene checks confirm only `name`/`description` frontmatter and zero Goblin Return or vendor-specific references.
