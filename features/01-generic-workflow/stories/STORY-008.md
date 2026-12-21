# STORY-008 · Preview a generic workflow with --dry-run

**Implemented** · Depends on: [STORY-007](STORY-007.md) · [Feature 01](../FEATURE.md)

Update `--dry-run` so the user can inspect a resolved generic workflow before invoking an agent or modifying git state.

## Acceptance criteria

- Running `tools/ralph --dry-run` (with `--workflow` and `--param` flags, or with `--resume` on an unfinished run) validates `workflow.json`, parameters, and step prompt files.
- Prints the planned (or resumed) `run_id`, branch name, pass limit, `protected` globs, and each step's `id`, `prompt` path, resolved `writes`, and resolved `check` command.
- Does not create a git branch, write files, modify `.ralph/state.json`, or invoke any agent.
- Exits `0` on valid configuration and non-zero with a clear error on invalid workflow or parameters.

## Review case

Stub test runs `--dry-run` on a sample workflow, verifies all resolved steps appear in stdout, and confirms zero agent calls, clean `git status`, and no new branch created.
