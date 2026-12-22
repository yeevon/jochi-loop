# Feature 08 · `jochi-loop init` starter workflows

**Proposed** · Optional · Depends on: [Feature 07](../07-settings-agent-defaults/FEATURE.md) · [Feature index](../README.md)

As a user who has outgrown the quick run, I want to generate a working starter workflow in my repository, so I can customize steps, prompts, and checks from something that already passes `--dry-run`, instead of writing them from scratch.

## Context

The bundled examples (`examples/two-step/`, `examples/diamond/`) show the workflow format, but adopting one means copying files by hand and renaming paths. This feature is optional: if the agent setup guide from [Feature 05](../05-rename-and-docs/FEATURE.md) (`skills/jochi-setup/`) or a README pointer to the examples proves enough, it can be dropped.

## Scope

- `tools/jochi-loop init [--template NAME]` writes starter files into the current repository:
  - templates: `single` (one step with a prompt and a `text`-format check, matching the quick run), `two-step` (linear), and `diamond` (concurrent specialists and a reviewer), built from the existing examples;
  - files: `workflow.json`, `prompts/`, and `checks/`.
- Refuses to overwrite existing files and refuses outside a git repository. It never commits.
- Prints the next commands: `--dry-run`, then a first run.
- The generated workflow passes `--dry-run` as generated.

## Out of scope

- An interactive wizard.
- Templates for specific domains or languages.
- Editing or migrating an existing workflow.

## Exit criteria

- Tests cover each template (files written, `--dry-run` passes), overwrite and non-repository refusals, and that nothing is committed.
- Proven by generating each template in an empty disposable repository and running `--dry-run`, plus one real run of the `single` template with a manual `git log` audit.

## Stories

*To be broken down when this feature starts.*
