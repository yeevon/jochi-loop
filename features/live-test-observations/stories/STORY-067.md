# STORY-067 · Tell a rerun step what earlier passes decided

**Implemented** (not yet committed) · Origin: [F-26](../F-26.md) · Decision: [D-13](../../../LESSONS.md#d-13--a-rerun-step-is-told-what-earlier-passes-decided)

A step that runs again in the same run is given the earlier decisions that concern it, so each round builds on the last instead of undoing it.

## Acceptance criteria

- **Record:** each pass that ends with findings keeps them (owner, check, reason) in the step's `attempt_history`, so the reason for a send-back outlives the rerun that fixes it. States saved by earlier versions still load and resume.
- **Prompt:** a new `Earlier passes` section lists, oldest first, the findings this step reported and the findings sent to it, each with its pass number, the reporting step, and the owner. It names `.jochi/progress.md` and the run's `pass-NN.md` files as the full record. On a step's first pass with no such findings it says `None.`
- **Rule:** the section tells the agent to read these before deciding, and to treat them as settled, even debatable ones. It may reverse one only if it made something fail or contradicts the step instructions or their sources, and says which in its finding or final message; preference is not a reason. It judges everything else in the current files afresh.
- **The author's prompt wins:** if the step instructions say to disregard earlier passes, the agent follows them. The runner does not detect, warn about, or override that choice.
- **No configuration:** no new `workflow.json` key.
- **`Previous findings` is unchanged:** it still lists only what the active step must fix now.
- **Docs:** `docs/reference.md`, `skills/jochi-pass/SKILL.md`, and a decision in `LESSONS.md`.
- **Bounded:** each listed reason is flattened to one line and cut at 600 characters; the state keeps it whole.

## Tests

`tests/test_earlier_passes.py`:
- A reviewer that sends work back twice sees both of its findings on its third pass, and the fixing step sees both on its second rerun.
- Findings between two other steps are not listed.
- A newline in a reason cannot add a bullet.
- Resuming keeps the history, and a state without the new field resumes.
- With two workers, prompts in isolated copies carry the same section.

## Out of scope

- Detecting that a file has returned to an earlier version.
- Letting a fixing step dispute a finding.
