---
name: ralph-loop
description: Use when you are one pass of an external Ralph run for Goblin Return RPG and the prompt names a single stage to complete.
---

# One Ralph pass

The project owner starts a run with `tools/ralph DAY`. That script starts each pass as a fresh session, checks the result and decides whether to retry or advance. You do not repeat, count passes, choose a revision or commit.

## Inputs

The stage, roles, writable paths, preflight rows and findings in your prompt.

## Steps

1. Read each listed skill file and complete that skill's output for this stage only.
2. Run the stage check named in the prompt. Fix every finding your skills own. Leave other stages untouched.
3. If the source is incomplete or a decision needs the project owner, write blocked.json in the revision folder with owner, reason and the evidence you checked.
4. Stop. Never weaken a check to get a pass.

Edits outside the writable paths are reverted. Edits to evaluation/, ralph/, tests/, tools/ or .agents/ stop the run.

## Output

The stage's artifacts and a final message naming what you changed and the last check output.

## Example

- Valid final message: "Added coverage for the ford walk and the closed bridge. Stage 1 check prints no findings."
- Rejected final message: "Everything passes." The runner ignores it and runs the check itself.

## Done

The stage check in the prompt prints no finding owned by the listed skills, or blocked.json explains why it cannot.
