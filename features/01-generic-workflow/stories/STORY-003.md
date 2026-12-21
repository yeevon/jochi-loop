# STORY-003 · Accept named CLI parameters and substitute placeholders

**Implemented** · Depends on: [STORY-002](STORY-002.md) · [Feature 01](../FEATURE.md)

Replace the hardcoded positional `DAY` argument with named parameters declared in `workflow.json` and substitute them into step paths and check commands.

## Acceptance criteria

- CLI accepts repeated `--param KEY=VALUE` arguments (for example `--param day=001`) instead of a hardcoded `day` integer argument.
- Before pass 0 on a fresh run, validate provided parameters against `workflow.json`'s `parameters` list:
  - Fail with `Stop` if any declared parameter is missing.
  - Fail with `Stop` if an undeclared parameter is passed or if a `--param` value lacks `=`.
- On `--resume`, restore `workflow` and `params` from `.ralph/state.json` in the target repository instead of requiring the user to re-pass `--param`; fail with `Stop` if the user passes a `--param` or `--workflow` that conflicts with the unfinished run.
- Substitute `{name}` placeholders cleanly into each step's `writes` globs and `check` command.
- Fail with `Stop` before pass 0 if a step references an unknown `{placeholder}` not declared in `parameters`.

## Review case

Unit tests verify missing parameter rejection, unknown parameter rejection, unknown placeholder rejection, and accurate substitution of `{day}` into `out/day-{day}/roster.json` and `check` commands.
