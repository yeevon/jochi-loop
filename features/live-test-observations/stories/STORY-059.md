# STORY-059 · Owner names are trimmed and exact; agent sessions get the step variables

**Implemented** (64ca1af) · Origin: [F-12](../F-12.md), [F-13](../F-13.md), [F-14](../F-14.md) · Decision: [D-05](../../../LESSONS.md#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace)

Follow-ups to the F-01 owner rule (D-03) found in the live test. One name rule, nothing to configure: trim the ends, reject whitespace inside, match exactly. Both runs of a check see the same step variables.

## Acceptance criteria

- **Trim:** an owner's leading and trailing whitespace is removed before matching; `" a\t"` is owned by step `a`, and `" tool-x "` is the label `tool-x`.
- **Inner whitespace:** an owner with whitespace inside it (`test a`, or a newline) halts the run with `check contract`. The message quotes the owner and lists the allowed step ids and the whitespace rule.
- **Case-sensitive:** `A` is not step `a`; it is a label on the active step. Any other non-whitespace characters are allowed.
- **Step ids:** a `workflow.json` step id with any whitespace stops the load with `Step id '<id>' must not contain whitespace`.
- **State:** a stored label must be a non-empty string without whitespace.
- **Agent session:** the agent runs with the same `JOCHI_STEP` and `JOCHI_ANCESTORS` as the runner's check run, in the main tree and in concurrent copies.
- **Docs:** `README.md`, `skills/jochi-setup/SKILL.md` and `LESSONS.md` (L-06, D-05, fix approaches) describe the rule.

## Tests

- `tests/test_checks.py`: trimmed step-id owner, trimmed label, case kept, free-form label characters, inner whitespace and newline owners left as owners.
- `tests/test_dag.py`: an owner `" test a "` halts the first pass with `check contract` (runner commits audited); a padded upstream owner `" step_a "` still retriggers `step_a`.
- `tests/test_state.py`: spaced and blank labels rejected; new contract message.
- `tests/test_workflow.py`: step ids with inner, leading or trailing whitespace rejected.
- `tests/test_runner.py`: in a two-step run, the agent's wrapped check and the runner's check log identical `JOCHI_STEP` and `JOCHI_ANCESTORS` for each step (fails without the fix).

## Not in scope

Case-insensitive matching or near-match warnings (rejected in D-05).
