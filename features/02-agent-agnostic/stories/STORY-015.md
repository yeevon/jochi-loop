# STORY-015 · Resume stopped or interrupted runs on a different agent

**Implemented** · Depends on: [STORY-014](STORY-014.md) · [Feature 02](../FEATURE.md)

Enable `--resume --agent <other>` to continue any incomplete run on a different agent from the first unfinished step without redoing completed steps.

## Acceptance criteria

- Allow `--resume` to continue any non-complete run (`stop_reason != 'complete'`), including interrupted runs (`finished=False`) and runs stopped on `limit`, `repeated ...`, `blocked`, or `checks modified`.
- Reject `--resume` when no `.ralph/state.json` exists or when `stop_reason == 'complete'`.
- Preserve Feature 01 behavior when starting WITHOUT `--resume`: an unfinished run (`finished=False`) still raises `Stop` asking for `--resume`, while a stopped run (`finished=True`) allows starting a new `run-NNN`.
- When resuming a non-complete stopped run:
  - Clear `stop_reason = None` and `finished = False`.
  - If resuming after a `repeated ...` stop, clear `failure = None` so the new agent gets a fresh attempt on the active step while keeping existing `findings`.
  - If resuming after `stop_reason == 'blocked'` and repo-root `blocked.json` still exists, raise `Stop` instructing the user to remove `blocked.json` first rather than burning a pass.
  - Keep BUG-002's pass-limit guard: if `state['passes'] >= self.limit`, raise `Stop` before pass execution so resuming after `limit` requires a higher `--limit`.
- Switching `--agent` on `--resume` never resets `step_index`, `step_id`, `passes`, `findings`, `workflow`, or `params`, and never re-runs steps that already passed.

## Review case

Stub tests verify: (1) starting a 2-step run on agent A with `--limit 1` passes step 1 and stops, then `--resume --agent B --limit 3` runs only step 2 under agent B and completes; (2) resuming after a `repeated` stop on agent A using agent B succeeds on step 1; (3) `.ralph/progress.md` shows agent A on earlier passes and agent B on resumed passes; and (4) `--resume` on a `complete` run or with unchanged `blocked.json` raises `Stop`.
