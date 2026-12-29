# jochi-loop pass · Step {step_id}

You are one fresh pass of an external workflow loop. Complete step `{step_id}` only, run its check command, and stop. The runner decides whether to retry or advance. Do not count passes, commit changes, or edit files outside the writable paths below.

## Parameters

{parameters}

## Step instructions ({prompt_path})

{instructions}

## Paths

- Writable paths: {writes}
- Common blocker path: `blocked.json`
- Common upstream report path: `upstream.json`
- Earlier steps this step builds on: {ancestors}
- Protected paths: {protected}

Edits outside the writable paths are reverted and fail the pass. Modifying any protected path or `.jochi/**` immediately halts the run.

## Previous findings

{findings}

## Earlier passes

{earlier}

## Verification and blockers

Run `{check}` from the repository root and fix every finding owned by `{step_id}`. This runs the step's check and then undoes any files the check itself writes, so run it exactly as shown; the runner runs the check again after your pass and keeps those writes. If `{check}` exits non-zero solely with findings owned by an upstream step, leave them reported and stop so the runner retriggers that upstream step — never suppress upstream findings, edit files belonging to other steps, or write `blocked.json` for upstream findings.

If `{step_id}` cannot be done correctly because the output of an earlier step listed above is wrong, write `upstream.json` at the repository root with `owner` set to that step's id, a non-empty string `reason` saying what is wrong, and a non-empty list of strings `evidence` describing what you checked, then stop. The runner reruns that step with your report and then reruns `{step_id}`. Never edit the earlier step's files yourself, and do not use `upstream.json` for problems you can fix in `{step_id}`.

If `{step_id}` cannot proceed because required input is missing or a decision requires the project owner, write `blocked.json` at the repository root with non-empty string `owner`, non-empty string `reason`, and a non-empty list of strings `evidence` describing what you checked, then stop.
