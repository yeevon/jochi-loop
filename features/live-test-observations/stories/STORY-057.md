# STORY-057 · jochi owns the finding-owner rule

**Implemented** (7a22f45) · Origin: [F-01](../F-01.md) · Decision: [D-03](../../../LESSONS.md#d-03--jochi-owns-the-owner-rule)

A check that wraps an existing tool can pass the tool's own owner names through without an adapter. jochi assigns every finding by one fixed rule, with nothing for the workflow author to configure.

## Acceptance criteria

- **Step-id owners are unchanged:** the active step or an ancestor gets the finding (an ancestor is retriggered); a sibling or downstream step id halts with `check contract`.
- **Other names become labels:** an owner that is not a step id belongs to the active step and is stored as `label`. A missing or `null` owner belongs to the active step with no label. A blank or non-string owner is still a `check-output` finding.
- **Labels are visible:** the next pass's prompt lists a labeled finding as `- <step> (<label>) · <check> · <reason>`.
- **Labels keep failures distinct:** failure identity includes the label when present, so two tools reporting the same `check` for one step do not trigger an early `repeated` stop. Unlabeled findings hash exactly as before (pinned by a test against the pre-change id).
- **Checks get context:** every check runs with `JOCHI_STEP` and `JOCHI_ANCESTORS` (a JSON list in topological order).
- **State validation:** a saved finding's `label`, when present, must be a non-empty string.
- **Docs:** `README.md` (findings contract, `check contract` row) and `skills/jochi-setup/SKILL.md` (findings contract, rules, common mistakes) describe the rule and the environment variables.

## Tests

- `tests/test_checks.py`: label and missing-owner parsing, blank and non-string owners, exact matching, label in failure identity, stable unlabeled ids, environment variables.
- `tests/test_dag.py`: `test_owners_that_are_not_step_ids_belong_to_the_active_step_as_labels` (labels and missing owners stay on the reviewer, a second tool with the same `check` does not repeat, a step-id owner still retriggers `step_a`, prompts show labels, runner commits audited). The BUG-009 resume test now halts through a downstream step id, since unknown names no longer halt.
- `tests/test_guards.py`, `tests/test_state.py`: owner contract messages and `label` validation.

## Review case

A goblin-return-rpg stage check that reports skill names such as `coordinator` runs unchanged; its findings land on the active stage step with the skill name as the label.
