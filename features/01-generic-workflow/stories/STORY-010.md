# STORY-010 · Prove Feature 01 on a real 2-step workflow run

**Implemented** · Depends on: [STORY-009](STORY-009.md) · [Feature 01](../FEATURE.md)

Prove the generic sequential runner end to end against a real coding agent (Design Rule 1) before starting Feature 02.

## Acceptance criteria

- Create a minimal, domain-neutral 2-step example workflow (for example under an `examples/` folder or disposable test repo) with:
  - 1 parameter (such as `item`)
  - 2 sequential steps, each with a short markdown prompt, a single output file in `writes`, and a real shell/Python check script emitting JSON findings on failure
  - `protected` globs covering the check scripts, prompts, and `workflow.json`
- Run `tools/ralph --dry-run` first and confirm clean preview output.
- Run `tools/ralph` end to end with a real agent (no stub) so step 1 and step 2 both execute and pass their external checks.
- Verify at least one real retry cycle (a real failing check whose JSON findings are fed into the next fresh pass and fixed).
- Confirm git commits, `.ralph/state.json` (`stop_reason: "complete"`), `.ralph/progress.md`, and `.ralph/runs/<run_id>/pass-NN.md` in the target repo match the actual run, while `jochi-loop` itself stays clean.

## Review case

Inspect the resulting run branch, `git log`, `.ralph/state.json`, `.ralph/progress.md`, and the two generated output files from the real agent run, confirming all checks exit `0`.
