# Feature 02 · Agent-agnostic execution and cross-agent resume

**Implemented** · Depends on: [Feature 01](../01-generic-workflow/FEATURE.md) · [Feature index](../README.md)

As a project owner, I want to choose which coding agent runs a workflow from the command line and resume a stopped run on a different agent without losing finished steps.

## Context

[ralph/runner.py](../../ralph/runner.py) currently hard-codes `codex exec` invocation, and the `ralph-loop` skill sits under `.agents/`. To avoid vendor lock-in and survive token/quota limits mid-run, the runner and all skills must be agent-agnostic.

## Scope

- **Agent configuration:**
  - Declarative `agents` config mapping agent names (e.g., `codex`, `claude`, `gemini`) to a command template (`command`, `cwd`, prompt via stdin or `{prompt}`/file, final message capture via stdout or `{message_file}`) plus `default_agent`.
  - Model and effort flags live inside the agent config entry, never in runner code or `workflow.json`.
  - Replace the hard-coded `codex exec` invocation with declarative agent command execution.
- **CLI agent selection:**
  - One agent runs every step of a run, selected via `--agent <name>` (falling back to `default_agent`).
  - Steps never name an agent. (Per-step model/tier routing is deferred to [I-001](../IDEAS.md#i-001--per-step-model-or-tier-routing).)
  - Validate that the chosen agent exists in config and its executable is available before pass 0.
- **Cross-agent resume:**
  - Everything a run has achieved lives on disk: output files, completed step status, and active step findings.
  - Nothing agent-private (session IDs, memory, caches) is required to continue.
  - `tools/ralph ... --resume --agent <other>` continues from the first unfinished step on the new agent without re-running passed steps.
- **Observability:**
  - Progress log (`.ralph/progress.md`) and run state (`.ralph/state.json`) in the target repository record which agent ran each attempt.
- **Neutral skills layout:**
  - Move `ralph-loop` skill from `.agents/skills/` into neutral `skills/ralph-loop/SKILL.md`.
  - Skill files use plain markdown with no agent-specific tool names, slash commands, or vendor frontmatter beyond `name` and `description`.

## Out of scope

- Per-step model/effort overrides within a single run (see [I-001](../IDEAS.md#i-001--per-step-model-or-tier-routing)).
- Dependency graph scheduling and cross-step retriggering (Feature 03).
- Concurrent step execution (Feature 04).

## Exit criteria

- Stub tests cover multiple configured agents (stdin vs prompt arg, stdout vs message file), unknown/missing agent failure before pass 0, progress log agent attribution, and switching agents on `--resume`.
- Proven on a real run: start a multi-step workflow on one real agent, stop after step 1 passes, and resume to completion on a different real agent without redoing step 1.

## Stories

| Story | Depends on |
| --- | --- |
| [STORY-011 · Load and validate declarative agents configuration (`agents.json`)](stories/STORY-011.md) | None |
| [STORY-012 · Select agent via `--agent` and validate executable before pass 0](stories/STORY-012.md) | STORY-011 |
| [STORY-013 · Invoke configured agents via command templates](stories/STORY-013.md) | STORY-012 |
| [STORY-014 · Record active agent in state, progress log, and `--dry-run`](stories/STORY-014.md) | STORY-013 |
| [STORY-015 · Resume stopped or interrupted runs on a different agent](stories/STORY-015.md) | STORY-014 |
| [STORY-016 · Move and rewrite `skills/ralph-loop/SKILL.md` to be agent-agnostic](stories/STORY-016.md) | None |
| [STORY-017 · Add standalone tests for multi-agent execution and cross-agent resume](stories/STORY-017.md) | STORY-015, STORY-016 |
| [STORY-018 · Prove Feature 02 on a real cross-agent resume run](stories/STORY-018.md) | STORY-017 |

## Bugs

| Bug | Severity | Status |
| --- | --- | --- |
| [BUG-005 · Agent `cwd` allows non-directory placeholders (`{prompt}`, `{prompt_file}`, `{message_file}`)](bugs/BUG-005.md) | Low | Fixed |
| [BUG-006 · Relative `command[0]` breaks with non-root `cwd`, and missing `cwd` is misreported as missing executable](bugs/BUG-006.md) | Low | Fixed |
