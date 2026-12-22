# STORY-054 · Add the agent setup guide

**Implemented** · Depends on: [STORY-053](STORY-053.md) · [Feature 05](../FEATURE.md)

Add `skills/jochi-setup/SKILL.md`, a product skill an agent follows when a user asks it to set up jochi-loop in their project. The README stays the guide for people. This one is a structured procedure with a check at every step.

## Acceptance criteria

- Frontmatter has exactly `name: jochi-setup` and a `description` saying when to use it ("set up jochi-loop in this project").
- **Gather inputs first:** the goal; the steps; each step's output files; how each output is verified (an existing test command or a new check); which agent CLI the user has. Ask the user only what the repository cannot answer.
- **Procedure,** each step with the command that verifies it:
  1. Prerequisites: a git repository with at least one commit and a clean tree; `python3`; the jochi-loop checkout's path; an agent CLI on `PATH`. Find installed agents by reading the bundled `jochi/agents.json` and checking each executable with `command -v`. If none is installed, add a repository `agents.json` entry for the user's CLI.
  2. Shape: one step, a linear chain (`after`), or a graph of steps with a reviewer that can send work back to an upstream step.
  3. `workflow.json`: `parameters`, `protected` (always `checks/**`, `prompts/**`, `workflow.json`), and steps with `id`, `prompt`, `writes`, `check`, `after`.
  4. Prompts: one file per step under `prompts/`, describing only that step's output.
  5. Checks: one script per step under `checks/`, following the findings contract (exit 0 passes; otherwise print a JSON list of `{owner, check, reason}`).
  6. Run `tools/jochi-loop --dry-run` (with `--param` values) until it is clean.
  7. Commit the setup files, because a run refuses a dirty tree.
- **Templates in the guide:** a `workflow.json`, a prompt, and a stdlib-only Python check script. The check template includes the pattern for wrapping an existing test command: on failure, report one finding owned by the step with the tail of the output as `reason` and **no `check` name**, so the failure identity changes with the output and a fixable failure does not stop as `repeated` after two tries.
- **Rules:**
  - Steps that may run at the same time need disjoint `writes`.
  - Outputs must not be gitignored.
  - A check that reports an upstream step's fault uses that step as `owner`.
  - Never weaken a check to make it pass.
- **Common mistakes,** with symptom and fix: dirty tree, unknown `{param}`, overlapping `writes`, a check printing non-JSON, a protected path the agent needs to edit.
- **Hand-off:** give the user the exact run command and stop. Never start a real run without the user's go-ahead, because it spends their agent quota. Never run setup from inside a jochi-loop pass.
- **Neutral wording:** no vendor or product names, like `skills/jochi-pass/`. `AGENTS.md`'s neutrality rule covers `skills/jochi-setup/`.
- **Tests:**
  - a hygiene test, like the pass skill's: exact frontmatter, forbidden terms, required terms (`tools/jochi-loop`, `workflow.json`, `writes`, `protected`, `--dry-run`, `owner`, `reason`);
  - a test that extracts the guide's `workflow.json` template and loads it with `load_workflow`;
  - a test that extracts the check-script template and runs it against a passing and a failing case, asserting the findings contract.

## Review case

Read the guide as an agent would: every step names its verification. Both template tests pass.
