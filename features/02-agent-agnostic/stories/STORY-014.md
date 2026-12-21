# STORY-014 · Record active agent in state, progress log, and `--dry-run`

**Implemented** · Depends on: [STORY-013](STORY-013.md) · [Feature 02](../FEATURE.md)

Record which agent ran every attempt so run state, progress history, and dry-run previews are transparent across agent switches.

## Acceptance criteria

- Store `agent` (the active agent name) in `.ralph/state.json` on start and update it on every pass (reflecting any agent switch on `--resume`).
- Include `· agent <name>` in every line appended to `.ralph/progress.md` (for example: `- <timestamp> · <run_id> · agent <name> · step <step_id> · pass <N> · check exit <rc> · failure <id> · base <sha>`).
- Update `Runner.dry_run()` to validate the agents config, selected agent, and executable, and print the selected agent name and command template (preserving `{prompt}`/`{prompt_file}`/`{message_file}` placeholders without invoking the agent or dumping raw prompts).
- Keep all Feature 01 state keys intact alongside `agent`.

## Review case

Stub tests verify `.ralph/state.json` contains `agent`, `.ralph/progress.md` records the agent name on every pass line, and `--dry-run --agent <name>` prints the chosen agent and command template without modifying git or files.
