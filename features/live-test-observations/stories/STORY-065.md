# STORY-065 · Agents send work back with upstream.json

**Implemented** (3feb86b) · Origin: [F-11](../F-11.md) · Decision: [D-11](../../../LESSONS.md#d-11--agents-send-work-back-with-upstreamjson)

An agent that finds a defect in an earlier step's output can have that step rerun, instead of only reporting it or stopping the run with `blocked.json`.

## Acceptance criteria

- **Report:** a root `upstream.json` with `owner` (an ancestor of the active step, trimmed, exact), non-empty `reason`, and a non-empty `evidence` list of strings. It is a common write path like `blocked.json`, also in isolated copies.
- **Effect:** the runner removes the file (never committed), skips the step's check for that pass, and records a finding owned by the ancestor with check `upstream` and reason `<reason> (reported by <step>; evidence: <a>; <b>)`, each part flattened to one line. The ancestor reruns with it in its prompt and its descendants reset. The runner prints `Step <step> sent work back to <owner>: <reason>`.
- **Invalid reports:** any other owner (a later step, itself, a different case, any owner for a step with no ancestors) or a malformed file is dropped with `Ignored invalid upstream.json from step <step>: <problem>`, becomes an `upstream` finding on the active step, and the check runs as usual.
- **Precedence:** a halt or a valid `blocked.json` in the same pass wins and the report is dropped; a pass that broke the path rules has its report ignored, with a notice.
- **Disagreement:** every report to the same ancestor shares one failure id, so a second report in a row from the same step stops as `repeated`. The F-09 count and the per-step limit apply.
- **Prompt and skill:** the prompt lists the common upstream report path, the active step's ancestors (or says it has none), and when to use it; `jochi-pass` says the same.
- **Docs:** README (Sending work back, `writes`), `jochi-pass`, `LESSONS.md` (D-11, fix approach).

## Tests

`tests/test_upstream.py`:
- The earlier step reruns with the report, the reporting step follows, and the run completes; the reporting pass runs no check; prompts list ancestors; a newline in the reason cannot add a bullet; the file is in no commit.
- Invalid reports (a later step, itself, a different case, no evidence, blank reason, not an object, not JSON) fail the reporting step with an `upstream` finding and leave the earlier step passed.
- An owner with surrounding whitespace is trimmed.
- `blocked.json` wins; a path violation drops the report.
- A reworded second report in a row stops as `repeated`.
- With two workers, a report on a shared ancestor supersedes the later sibling and the diamond completes.

Removing the check skip, the ancestor rule, the cleanup when a blocker wins, the flattening, or the common write path fails these tests.
