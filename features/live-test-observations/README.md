# Live Test Observations

Issues observed while using jochi-loop on a real target repo. Source: a live friction log kept during the trial. The doc is only where test results from the trial are dropped so they can be synced here. Status, fixes and decisions are tracked in this folder and in [LESSONS.md](../../LESSONS.md).

## Trial

Set up a stages 0 to 4 workflow in `goblin-return-rpg` on branch `jochi-loop`, leaving the Ralph loop and its skills untouched, to compare results with Ralph and to find what makes jochi-loop harder to adopt than it should be. Both projects are ours, so each item is a candidate fix in this repo. Started 2026-12-22.

- Dry runs and a no-op trial first, then three real runs on day 1 (run-001 to run-003, 20-pass limit) after the owner approved spending agent quota.
- Only friction caused by jochi-loop itself is logged. Problems from how the target repo is set up are left out.

Lessons learned, fix approaches, and architectural decisions from these tests are in [LESSONS.md](../../LESSONS.md).

IDs: `F-NN` is an observed issue, `D-NN` is an architectural decision, and `L-NN` is a lesson. The numbers are independent: D-02 has nothing to do with F-02. The index below and each issue file name the decisions that apply to it, and each decision names its issues.

## Status values

- **Open**: seen, not fixed.
- **Confirmed**: reproduced in a dry run or run.
- **Fixed**: fixed, with the jochi-loop commit.

Items stay here as observations. They are not stories: pick one up only when the owner decides to, and follow the repo workflow rules (a `BUG-NNN` doc with a regression test for defects, a story for new behavior).

## Index

| ID | Observation | Status | Decisions | Related |
| --- | --- | --- | --- | --- |
| [F-01](F-01.md) | Check owners must be step ids | Fixed (7a22f45) | [D-03](../../LESSONS.md#d-03--jochi-owns-the-owner-rule) accepted (D-01 superseded) | [STORY-057](stories/STORY-057.md) |
| [F-02](F-02.md) | No derived or per-step parameters | Fixed (74041ea) | | |
| [F-03](F-03.md) | Review steps need a prompt file each | Fixed (74041ea) | | F-02 |
| [F-04](F-04.md) | Checks run inside the agent session, so their writes fail the pass | Fixed (c66aba7) | [D-04](../../LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts) accepted (D-02 superseded) | [STORY-058](stories/STORY-058.md), [WATCH-011](../backlog/WATCH-011.md), F-08 |
| [F-05](F-05.md) | The dry run does not run check commands | Fixed (0703b24) | | [WATCH-002](../backlog/WATCH-002.md) |
| [F-06](F-06.md) | Shared write paths are repeated in every step | Fixed (0703b24) | | |
| [F-07](F-07.md) | No run-start hook for preparing the working tree | Fixed (c2af204) | [D-12](../../LESSONS.md#d-12--command-steps-run-a-command-instead-of-an-agent) accepted | [STORY-066](stories/STORY-066.md), F-08 |
| [F-08](F-08.md) | No step type that runs a command without an agent | Fixed (c2af204) | [D-12](../../LESSONS.md#d-12--command-steps-run-a-command-instead-of-an-agent) accepted | [STORY-066](stories/STORY-066.md), F-04, F-07 |
| [F-09](F-09.md) | Repeat detection only compares consecutive failures | Fixed (c7e7806) | [D-10](../../LESSONS.md#d-10--a-failure-that-returns-3-times-since-the-step-last-passed-is-a-repeat) accepted | [STORY-064](stories/STORY-064.md), F-10, [WATCH-004](../backlog/WATCH-004.md) |
| [F-10](F-10.md) | Review sessions use up the pass limit | Fixed (6eb6851) | [D-08](../../LESSONS.md#d-08--the-pass-limit-is-per-step-the-loop-is-the-highest-step-count) accepted | [STORY-062](stories/STORY-062.md), F-09 |
| [F-11](F-11.md) | An agent cannot send work upstream | Fixed (3feb86b) | [D-11](../../LESSONS.md#d-11--agents-send-work-back-with-upstreamjson) accepted | [STORY-065](stories/STORY-065.md), F-01, F-09 |
| [F-12](F-12.md) | A typo of a step id becomes a label instead of halting | Fixed (64ca1af) | [D-05](../../LESSONS.md#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace) accepted | [STORY-059](stories/STORY-059.md), F-01 |
| [F-13](F-13.md) | Finding labels are not sanitized | Fixed (64ca1af) | [D-05](../../LESSONS.md#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace) accepted | [STORY-059](stories/STORY-059.md), F-01 |
| [F-14](F-14.md) | JOCHI_STEP and JOCHI_ANCESTORS exist only in the runner's check run | Fixed (64ca1af) | [D-05](../../LESSONS.md#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace) accepted | [STORY-059](stories/STORY-059.md), F-01, F-04 |
| [F-15](F-15.md) | Restoring after a check deletes tracked files with non-ASCII names | Fixed (a10da59) | follow-up to [D-04](../../LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts) | F-04 |
| [F-16](F-16.md) | A check killed mid-run leaves its writes behind | Fixed (9e9b099) | [D-06](../../LESSONS.md#d-06--jochi-owns-stopping-ctrl-c-a-closed-terminal-or---stop) accepted | [STORY-060](stories/STORY-060.md), F-04 |
| [F-17](F-17.md) | `--timeout` does not bound `--run-check` | Fixed (2aef6da) | [D-07](../../LESSONS.md#d-07--checks-have-their-own-timeout) accepted (D-06 for the first part) | [STORY-061](stories/STORY-061.md), [STORY-060](stories/STORY-060.md), F-04 |
| [F-18](F-18.md) | The runner leaves the repository on the run branch | Fixed (2a35f07) | [D-09](../../LESSONS.md#d-09--a-run-ends-on-its-branch-and-says-how-to-get-back) accepted | [STORY-063](stories/STORY-063.md), [STORY-060](stories/STORY-060.md) |
| [F-19](F-19.md) | The undo in `--run-check` fails when `.git` is read-only | Fixed (5938e83) | follow-up to [D-04](../../LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts) | F-04, F-15 |
| [F-20](F-20.md) | A run of only command steps still needs a working agent | Fixed (41a2437) | | F-07, F-08 |
| [F-21](F-21.md) | The stop line says `step complete` when a run is stopped before its first pass | Fixed (41a2437) | | [STORY-060](stories/STORY-060.md) |
| [F-22](F-22.md) | The built-in agent list has no entry for agy, and its gemini entry no longer works | Fixed (41a2437) | | F-19 |
| [F-23](F-23.md) | A step var whose value contains a placeholder is never resolved | Fixed (f14419e) | | F-03 |
| [F-24](F-24.md) | A misspelled placeholder in a prompt file stays as literal text without a warning | Fixed (f14419e) | | F-03 |
| [F-25](F-25.md) | A `repeated` stop names only a hash, so a producer and reviewer disagreeing takes digging to see | Fixed (f14419e) | | F-09, F-11 |
| [F-26](F-26.md) | A rerun step is not told what was decided in earlier passes, so rounds can undo each other | Fixed (not yet committed) | [D-13](../../LESSONS.md#d-13--a-rerun-step-is-told-what-earlier-passes-decided) accepted | [STORY-067](stories/STORY-067.md), [WATCH-016](../backlog/WATCH-016.md), [WATCH-017](../backlog/WATCH-017.md) |

## Setup effort (from the trial)

The first setup took one pass and no dry-run iterations, but it needed four more adapter changes before a run got past stage 0 and into stage 1 (F-04, F-07, and a goblin-side source digest check). Files added in the target repo: `workflow.json` (9 steps, 136 lines), five stage prompts and one shared review prompt (18 to 23 lines each), and one adapter script `jochi/checks/adapter.py` (72 lines). The adapter exists only to re-own findings from skill names to step ids, seal the plan baseline, and create the revision folder (F-01, F-04, F-07). Nothing in jochi-loop needed changing to get a clean dry run.

## Run results

No-op agent trial in a throwaway clone: the run stopped as `repeated` at stage-0 after 2 passes, with one commit per pass and one progress line per pass. The adapter's findings were accepted as valid owners. This exercised the failure path only.

Real runs on day 1 (20-pass limit, stages 0 to 4). The adapter and the stage 0 check changed between runs, so the runs are not like for like.

- **run-001 (revision r14):** stopped as `blocked` after 1 pass, then as `repeated` at stage 0 after 3 more passes. The stage 0 plan passed its check each time. Passes were lost to the revision folder not existing (F-07) and to check-made writes counted as path violations (F-04).
- **run-002 (r15):** stage 0 passed in 1 pass. Stage 1 stopped as `repeated` after 2 passes: the plan's source field held a path instead of the SHA-256, which the goblin stage 0 check does not catch. This is a goblin-side gap, worked around in the adapter. The stage-1 agent identified the defect but could not send it upstream (F-11).
- **run-003 (r16):** stage 0 passed in 1 pass. Stage 1 then alternated with review-1 until the pass limit: stage-1 ran 9 times (its check passed on 8), and review-1 ran 10 times and failed every time. The reviewer's failure ids cycled but never repeated twice in a row (F-09). Stages 2 to 4 were never reached.

**F-01 fix tests:** skill-named findings land on the active step with their label, review findings routed through `JOCHI_ANCESTORS` retrigger upstream, and a forced stage 0 defect was routed back to `stage-0` and fixed in two passes (details in [F-01](F-01.md)). Edge cases on a minimal three-step workflow:

- A downstream step id halts with `check contract`.
- A typo of an ancestor id becomes a label on the active step and does not halt ([F-12](F-12.md)).
- No owner, or the active step's own id, is assigned to the active step.
- An empty or non-string owner becomes a `check-output` finding.
- Mixed ancestor and skill owners retrigger the ancestor and keep the skill finding on the active step.
- Failure ids differ by label, ignore the reason when a check name is set, and collapse duplicates.
- A label with a newline forges a prompt bullet ([F-13](F-13.md)).
- `JOCHI_STEP` and `JOCHI_ANCESTORS` are correct in the runner's check run but missing in the agent session ([F-14](F-14.md)).

**F-04 fix tests:** with a stand-in agent, stage 0 passed in one pass and the check's baseline and receipt were committed without a `writes` entry. The wrapper's edge cases passed, and a bare check command still fails with a `paths` finding (details in [F-04](F-04.md)). Follow-ups: [F-15](F-15.md), [F-16](F-16.md), [F-17](F-17.md).

- **Real Codex run (throwaway clone, revision r20, two-pass limit):** stage 0 passed on pass 1 and stage 1 on pass 2, the first time any jochi run got through stage 1 on its first attempt (214 observations, 17 readings). No `paths` findings. The run stopped at the limit before review-1, so stage reviews are still untested after the F-01 and F-04 fixes.

**F-12 to F-17 fix tests (on main):** the owner-name rule, the step variables in the agent session, restoring non-ASCII names, and stopping with `--stop`, Ctrl-C or a closed terminal all behaved as designed (details in each issue file). The retest found one gap: `--run-check` ignored any timeout ([F-17](F-17.md)).

**F-18 fix tests (on main):** the return hint and the refusal behaved as designed; one gap, `--resume` from another branch found no run without naming the run branch, fixed as a follow-up (details in [F-18](F-18.md)).

**F-10 and F-17 gap fix tests (on main):** the per-step limit and `--check-timeout` behaved as designed (details in [F-10](F-10.md) and [F-17](F-17.md)).

- **run-004 (real Codex, revision r17, stages 0 to 4, `--limit 6`, 19 minutes, 13 passes):** stage 0 passed on pass 1 with no `paths` findings and no workarounds, and stage 1 passed on its first attempt in 5 minutes. `review-1` then failed on all 6 attempts while `stage-1` passed every rerun, so the run stopped as `limit` at loop 6 and never reached stages 2 to 4. The reviews were real and line-cited, and their findings changed every round (5, 4, 4, 1, 2, 3), so the loop does not converge on its own: a property of the target's review prompt, not of jochi-loop. The fixes for F-04 and F-12 to F-17 caused no trouble, and the run is resumable on `jochi/run-004`. Afterwards the repository was left on the run branch ([F-18](F-18.md)).
- **run-005 (real Codex, revision r18, loosened review prompt, `--limit 6`, 6 minutes, 2 passes):** stage 0 passed on pass 1. Stage 1 wrote 262 observations and 16 readings, then stopped as `blocked` on pass 2 with a valid `blocked.json`, because the r18 plan's IDs were bare labels that the producer could not assign. That is variance in the target's stage 0 output, not a jochi-loop fault; the blocker stopped the run with its evidence and no uncommitted files. The loosened review prompt is still untested. An earlier start from the wrong branch (F-18) was stopped before any pass and restarted.

**F-09 fix tests (on main):** the recurrence rule behaved as designed (details in [F-09](F-09.md)).

- **run-006 (real Codex, revision r19, plan ID rule, `--limit 6`, 11 minutes, 7 passes):** stage 0 and stage 1 passed on their first attempts. Review-1 failed three times, with the second and third failures identical, so the run stopped as `repeated` before using the limit. The reviewer, who reads the plan, reported records whose IDs carry different claims from the ones the plan assigns to them; the producer never sees the plan, so it cannot fix that. A target design contradiction, not a jochi-loop fault; the review prompt now excludes it.
- **run-007 (real Codex, revision r20, review prompt excluding ID-to-claim mismatches, `--limit 6`, 33 minutes, 17 passes):** the furthest any jochi run has got. Stage 0 and stage 1 passed first try, and review-1 passed on its third attempt (pass 6), so stage 1 was approved by an independent review for the first time. Stage 2 then passed its own check on every attempt, while review-2 failed on all 5 attempts with different line-citation and knowledge-record findings. On the sixth stage-2 attempt the agent wrote a valid `blocked.json`: the reviewer asked for player-knowledge states that the target's record schema cannot represent, and the schema files are protected. The run stopped as `blocked` at stage 2, loop 6, 17 passes; stages 3 and 4 were not reached. The cause is again the target (a review demanding what the producer's schema cannot express). jochi-loop behaved correctly, including the blocker, the per-step limit and a clean tree. The sandbox problem in [F-19](F-19.md) showed up during review-1.

**F-07, F-08, F-11 and F-18 gap fix tests (on main):** command steps, upstream reports and the resume hint behaved as designed (details in each issue file). Two small gaps were logged as [F-20](F-20.md) and [F-21](F-21.md). Switching agents when Codex neared its quota found [F-22](F-22.md).

**F-02, F-03, F-05, F-06 and F-20 to F-22 fix tests (fresh export of `main` at 362a6b3, one two-pass claude run):** all behaved as designed: computed values (including one built from another, the refusals, the undone writes, and the value kept on resume), one prompt file serving two steps with their own vars, write groups and their refusals, `--dry-run --run-checks` (crash, downstream owner, timeout, writes undone, exit 1), a command-only run with no agent installed, `step none` on an early stop, and the `agy` entry. Two gaps were logged as [F-23](F-23.md) (a var value's placeholders are never resolved) and [F-24](F-24.md) (a misspelled prompt placeholder passes silently). Not covered: a computed value inside a prompt file (covered by the test suite), and the older fixes.

**Second target repository (a small static site, local model, before the final `main` sync):** the run stopped `repeated` when the review step sent the same false findings back twice and the build step's retriggered pass changed nothing. Logged as [F-25](F-25.md) (the stop names only a hash); the other defects were in the target's checks and prompts.

- **run-008 (real agy with `--sandbox`, revision r22, review prompt excluding findings that need a protected-file change, 9 passes):** the first real run to reach stage 4. Passes 1 to 3 ran on 2026-12-22; the run was resumed on 2026-12-28 with `main` at 8c33ae6 and `--limit 6` (18 minutes, 6 passes). Stages 0 to 3 and reviews 1 to 3 all passed on their first attempts. On pass 8 the stage-4 agent wrote `upstream.json`: the stage 0 plan stored `dispositions` as a list, while the stage 4 check needs an object keyed by observation ID. The runner sent the work back to `stage-0`, the first upstream report from a real agent ([F-11](F-11.md)). Stage 0 corrected the plan, but its check refuses to seal a baseline once production files exist, so the agent wrote a valid `blocked.json` and the run stopped as `blocked` at loop 2.
  - **Loop:** resuming state saved by an earlier version worked, all 9 commits are runner commits, there were no `paths` findings, and the tree was clean at the end. No undo failure was reported under the sandbox ([F-19](F-19.md)).
  - **Target:** the stage 0 check accepts a plan format that stage 4 cannot read (run-007's plan has the same fault), and its baseline seal does not allow a rerun of stage 0 after stage 1.
  - **To consider:** a retrigger resets the later steps' status but keeps their files, so a check that requires those files to be absent can never pass on a rerun. The reference does not say this.
  - **Not covered:** a passing stage 4, review-4, a `repeated` stop ([F-25](F-25.md)), and concurrent steps ([BUG-022](../04-concurrent-isolation/bugs/BUG-022.md)).

Comparison with Ralph on day 1, as of run-003: Ralph's last run (r13) stopped as `repeated` at stage 0 after 4 passes, on a baseline error in the plan check. jochi's runs reached stage 1, but only after adapter changes, and no run had passed a stage review. Pass counts were not comparable because jochi counted each review as a pass (F-10). Since then, run-007 passed review-1 and reached stage 2, and the loop count from the F-10 fix makes pass counts comparable.

### SQL engine against SQLite (2026-12-28, codex, `--max-workers 2`)

A new local test repo: `design`, then `parser` and `values` in parallel, `engine`, `compare` (a command step with 1,083 queries) and `triage`. Run with the F-26 fix and, from the first comparison on, also with `ead4c97`.

- Both runs completed in 9 passes with one send-back (`triage` to `engine`, one `BETWEEN` bug): 1,074 of 1,083 queries matched at first, then all of them. Both engines also matched on all of 13,479 queries generated afterwards.
- The commit audit was clean on both (9 of 9) and no working copies were left behind. No jochi-loop fault was found.
- With the fix, the rerun steps opened the earlier pass records; without it, none did. One send-back was too few to show a difference in outcome.
- The first `triage` session on both sides read the comparison script outside the repo, because the report left out the table definitions. The `engine` sessions did not open that folder.
