---
name: jochi-pass
description: Use when executing one pass of an external tools/jochi-loop workflow run to complete the active step named in the prompt.
---

# One jochi-loop pass

The project owner starts or resumes an external workflow run with `tools/jochi-loop`. The runner launches each pass as a fresh session, runs the step's external check command afterward, and decides whether to retry, advance, or halt. Do not loop on your own, count passes, switch git branches, or create git commits.

## Inputs

Read the rendered prompt for this pass:

- Active step identifier and resolved workflow parameters
- Step instructions
- Declared writable path globs (`writes`), common blocker path (`blocked.json`), common upstream report path (`upstream.json`), the earlier steps this step builds on, and protected path globs (`protected` plus `.jochi/**`)
- Any active findings owned by the active step (from its own check or routed from a downstream review step)
- What earlier passes of this run decided about the active step (`Earlier passes`), and where their full record is
- The command that runs the active step's check (`tools/jochi-loop --run-check <check>`)

## Steps

If `Earlier passes` lists anything, first read the pass messages it points to. Those decisions are settled, even where you would have chosen differently: reverse one, or ask for the opposite, only if it made something fail or contradicts the step instructions or their sources, and say which. Preference is not a reason. Judge everything else in the current files afresh. Step instructions that say to disregard earlier passes win.

1. Complete only the active step named in the prompt. Leave outputs belonging to other steps untouched.
2. Edit only files matching the active step's declared `writes` globs (or repo-root `blocked.json` when blocked, or `upstream.json` when sending work back). Never modify any `protected` path or `.jochi/**`.
3. Run the check exactly as the prompt shows it (`tools/jochi-loop --run-check <check>`) from the repository root, and resolve every finding owned by the active step. That form undoes any files the check itself writes; running the bare check command instead can leave its writes behind and fail the pass. Never weaken or bypass a check. If `check` exits non-zero solely with findings owned by an upstream step, leave them reported and stop so the runner retriggers that upstream step — never suppress upstream findings, edit upstream files, or write `blocked.json` for them.
4. If the active step cannot be done correctly because the output of an earlier step listed in the prompt is wrong, write `upstream.json` at the repository root as a JSON object with `owner` set to that step's id, non-empty string `reason` saying what is wrong, and a non-empty list of strings `evidence` describing what you verified, then stop. The runner reruns that step with your report, then this one. Never edit the earlier step's files yourself, and never use `upstream.json` for problems you can fix in the active step.
5. If required input is missing or a decision requires the project owner, write `blocked.json` at the repository root as a JSON object with non-empty string `owner`, non-empty string `reason`, and a non-empty list of strings `evidence` describing what you verified.
6. Stop and return a concise final message summarizing what changed and the latest check result.

Edits outside the declared `writes` globs are reverted and fail the pass. Any edit to `protected` paths or `.jochi/**` immediately halts the run.

## Isolated working copy

When the run uses concurrent steps, your working directory is a temporary copy of the repository at the current commit, and other steps may be running in their own copies at the same time. Work only on the active step. Only the files matching your `writes` globs are copied back; anything else you change is discarded and reported as a `paths` finding. Commits you make inside the copy are discarded too. The check still runs from the repository root of that copy, and it is run again in the main repository after your files are copied back.

## Output

- The active step's declared output files (or repo-root `blocked.json` if blocked, or `upstream.json` to send work back)
- A concise final message naming the files changed and the outcome of running the `check` command

## Example

- Valid final message: "Wrote `out/lantern/spec.json` and fixed the missing `summary` field. Running `python3 checks/check_spec.py out/lantern/spec.json lantern` exited 0."
- Rejected final message: "Everything looks good and passes." The runner ignores self-reported claims and executes the `check` command itself.

## Done

The active step's `check` command exits `0` from the repository root (or exits non-zero solely with valid findings owned by an upstream step to retrigger) with only declared `writes` modified, or repo-root `blocked.json` records why the step cannot proceed, or repo-root `upstream.json` names the earlier step whose output must be fixed first.
