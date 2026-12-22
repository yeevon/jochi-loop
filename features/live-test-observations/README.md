# Live Test Observations

Issues observed while using jochi-loop on a real target repo. Source: the live friction log, a Google Doc that is actively updated (`jochi-loop friction log (goblin-return-rpg trial)`, doc id `1tRGk5edA6bhcMsNAsxGgiB_8mHNy593tBZzb7lG18Ig`). The doc is the source of truth until an item is copied here; update the entry here when the doc changes.

## Trial

Set up a stages 0 to 4 workflow in `goblin-return-rpg` on branch `jochi-loop`, leaving the Ralph loop and its skills untouched, to compare results with Ralph and to find what makes jochi-loop harder to adopt than it should be. Both projects are ours, so each item is a candidate fix in this repo. Started 2026-12-22.

- Dry run only until the owner approves a real run (a real run spends agent quota).
- Only friction caused by jochi-loop itself is logged. Problems from how the target repo is set up are left out.

Lessons learned, fix approaches, and architectural decisions from these tests are in [LESSONS.md](LESSONS.md).

## Status values

- **Open**: seen, not fixed.
- **Confirmed**: reproduced in a dry run or run.
- **Fixed**: fixed, with the jochi-loop commit.

Items stay here as observations. They are not stories: pick one up only when the owner decides to, and follow the repo workflow rules (a `BUG-NNN` doc with a regression test for defects, a story for new behavior).

## Index

| ID | Observation | Status | Related |
| --- | --- | --- | --- |
| [F-01](F-01.md) | Check owners must be step ids | Open | [WATCH-003](../backlog/WATCH-003.md) |
| [F-02](F-02.md) | No derived or per-step parameters | Open | |
| [F-03](F-03.md) | Review steps need a prompt file each | Open | F-02 |
| [F-04](F-04.md) | Checks with side effects | Open | [WATCH-011](../backlog/WATCH-011.md) |
| [F-05](F-05.md) | The dry run does not run check commands | Confirmed | [WATCH-002](../backlog/WATCH-002.md) |
| [F-06](F-06.md) | Shared write paths are repeated in every step | Open | |

## Setup effort (from the trial)

One pass and no dry-run iterations. Files added in the target repo: `workflow.json` (9 steps, 134 lines), five stage prompts and one shared review prompt (18 to 23 lines each), and one adapter script `jochi/checks/adapter.py` (64 lines). The adapter exists only to re-own findings from skill names to step ids and to run receipt and baseline side effects (F-01, F-04). Nothing in jochi-loop needed changing to get a clean dry run.

## Run results

No-op agent trial in a throwaway clone: the run stopped as `repeated` at stage-0 after 2 passes, with one commit per pass and one progress line per pass. The adapter's findings were accepted as valid owners. This exercises the failure path only; the success path, including check-made writes (F-04), is untested until a real run.

To be filled in after a real run: passes per stage, stop reasons, findings that repeated, and the comparison with Ralph's day 1 results.
