# Feature 02 · Agent-agnostic execution and cross-agent resume

**Proposed** · Depends on: [Feature 01](../01-generic-workflow/FEATURE.md) · [Feature index](../README.md)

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

*To be broken down next in `stories/`.*
