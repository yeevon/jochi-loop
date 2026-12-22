# STORY-035 · Characterize the check-output contract, agent message capture, and timeouts

**Implemented** · Phase B · Depends on: [STORY-033](STORY-033.md) · [Feature 03.1](../FEATURE.md)

Pin `Runner.run_check()`, `Runner._parse_check_findings()`, and `Runner.invoke()` edge behavior before STORY-040 moves the check contract into `ralph/checks.py`. The findings contract is what target-repo check authors depend on, and most of its branches are untested.

## Acceptance criteria

- **Findings contract** (table-driven via the check queue `raw_stdout`/`findings`), each asserting the exact recorded finding:
  - `id` used instead of `check` is normalized to `check`; `check` wins when both are present;
  - empty stdout; non-JSON; JSON non-list; empty list `[]` with non-zero exit; non-object item; missing/blank `owner`; missing/blank `reason`; non-string or blank `check`; non-string or blank `id` — each yields one `check-output` finding owned by the active step, with stdout/stderr snippets;
  - exit 0 with findings printed on stdout is a pass (exit code is authoritative).
- **Timeouts** (smallest workable `timeout`, stub/check sleep actions):
  - check timeout records one `timeout` finding owned by the active step;
  - agent timeout with a `message_file` agent keeps any partial message file, or empty when none;
  - agent timeout with a stdout agent keeps partial stdout when present;
  - agent timeouts print a `timed out after` line via `out` (check timeouts do not print today; pin that).
- **Agent message capture:**
  - a `message_file` agent that writes no file but prints stdout/stderr records `No final message (agent exited N)` with the output tail;
  - an agent producing no output at all records `No final message.` in `pass-NN.md`;
  - an agent exiting non-zero whose check passes still advances (agent exit code is not authoritative).
- If any case reveals a defect, record `BUG-NNN` and fix it on `main` with a regression test.

## Review case

Run `python3 -B dev/coverage.py` and confirm every `bad_output(...)` branch, the `id` alias, both timeout handlers, and the message-file fallback branches in `ralph/runner.py` execute. Confirm the added timeout tests add no more than a few seconds to the suite.
