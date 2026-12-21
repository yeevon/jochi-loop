# STORY-006 · Render a neutral, self-contained step prompt

**Implemented** · Depends on: [STORY-003](STORY-003.md) · [Feature 01](../FEATURE.md)

Replace the story-specific `ralph/PROMPT.md` with a domain-neutral prompt template so every fresh agent session receives everything it needs to complete the active step.

## Acceptance criteria

- Update `ralph/PROMPT.md` to remove all Goblin Return references (`day`, `revision`, `stage`, `roles`, `.agents/skills/`, `preflight`, `evaluation/`).
- Load the default prompt template relative to the `ralph` package (`Path(__file__).resolve().parent / "PROMPT.md"`) rather than the target repository root, so `jochi-loop` can run against external projects.
- Before pass 0, validate that every step's `prompt` file exists in the target repository; raise `Stop` if any file is missing.
- For each pass, render the prompt with:
  - active step `id` and resolved `parameters`
  - contents of (and path to) the step's markdown `prompt` file
  - resolved `writes` paths and `protected` rule reminder
  - resolved `check` command
  - previous findings for this step (or `None.` on the first attempt)
  - instructions for writing `blocked.json` at the repository root (with `owner`, `reason`, and `evidence`) if the step cannot proceed
- Rendered prompts contain no unexpanded `{placeholder}` tokens from the template.

## Review case

Unit tests render a prompt for a step with and without prior findings, verifying the step's markdown instructions, resolved `writes`, resolved `check`, and prior findings appear with no leftover template placeholders or Goblin Return terms.
