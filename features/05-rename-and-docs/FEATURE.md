# Feature 05 · Rename to jochi and refresh the docs

**Implemented** · Depends on: [Feature 04](../04-concurrent-isolation/FEATURE.md) · [Feature index](../README.md)

As a project owner, I want jochi-loop to carry its own name everywhere, and I want docs that get a new user, or the user's own agent, from nothing to a first run quickly, so the project stands on its own and is easy to adopt.

## Context

jochi-loop grew out of the external `ralph` runner in `goblin-return-rpg`, and kept the `ralph` name for its package, CLI, state folder, branches, and commit subjects (the "Keep `ralph` naming" guiding decision). It has since grown well past the Ralph loop pattern (DAG scheduling, cross-step retriggering, agent-agnostic resume, isolated concurrency), so the name now misleads more than it helps. The README gives the Ralph loop a nod as the origin.

Adoption also has a second angle besides the runtime features planned in [Feature 06](../06-quick-run/FEATURE.md) to [Feature 08](../08-init-scaffold/FEATURE.md): the user asks their own agent to set jochi-loop up in their project. The README is written for people. An agent needs a structured, verifiable procedure, so this feature adds an agent setup guide as a second product skill, next to the one an agent follows for a single pass.

## Naming decisions

| Thing | Before | After |
| --- | --- | --- |
| CLI | `tools/ralph` | `tools/jochi-loop` |
| Python package | `ralph/` (`python3 -m ralph.runner`) | `jochi/` (`python3 -m jochi.runner`) |
| Root variable in the CLI script | `RALPH_ROOT` | `JOCHI_ROOT` |
| State folder in target repos | `.ralph/` | `.jochi/` |
| Run branches | `ralph/<run_id>` | `jochi/<run_id>` |
| Commit subjects | `ralph <run_id> <step> pass <n> <outcome>` | `jochi <run_id> <step> pass <n> <outcome>` |
| Working copies | `ralph-<run_id>-<step>-*` | `jochi-<run_id>-<step>-*` |
| Error prefix | `Ralph stopped:` | `jochi-loop stopped:` |
| Prompt heading | `Ralph pass · Step <id>` | `jochi-loop pass · Step <id>` |
| Pass skill | `skills/ralph-loop/` | `skills/jochi-pass/` |
| Setup skill | none | `skills/jochi-setup/` |

- **No compatibility layer.** Runs started under the old names cannot be resumed. Only disposable test runs exist.
- **History stays as written.** Feature, story, and bug docs for Features 01 to 04 and `design/story-pipeline-design.md` keep the old names, because they record what was built. `features/README.md` gets a note about the rename and replaces the "Keep `ralph` naming" guiding decision.

## Scope

- Rename the package, CLI, runtime names, and skills as in the table, with behavior otherwise unchanged ([STORY-052](stories/STORY-052.md), [STORY-053](stories/STORY-053.md)).
- Add the agent setup guide `skills/jochi-setup/SKILL.md` ([STORY-054](stories/STORY-054.md)).
- Refresh `README.md` and the maintainer docs ([STORY-055](stories/STORY-055.md)).
- Prove it: no stray old names, a real run under the new names, and an agent following the setup guide ([STORY-056](stories/STORY-056.md)).

## Out of scope

- Renaming the repository or the `jochi-loop` project folder.
- Any behavior change beyond names.
- Migrating `.ralph/` state from old runs.

## Exit criteria

- The full gate passes, and `git grep -i ralph` finds the old name only in `features/` history, `design/`, the README's origin note, and the `features/README.md` rename note.
- A real run of `examples/diamond/` under the new names completes, with a manual `git log` audit confirming every commit on `jochi/<run_id>` starts with `jochi <run_id> `.
- An agent given only "set up jochi-loop in this project, following `skills/jochi-setup/SKILL.md`" produces, in a small disposable project, setup files that pass `--dry-run` and are committed.

## Proof (STORY-056)

Run on 2026-12-22 at jochi-loop `8664186` (the rename) with the bundled `codex` agent. The fixes found along the way landed in `ed2284d` (BUG-017 to BUG-021).

- **Stray names:** `git grep -i ralph` outside `features/` and `design/` matches only the README origin note.
- **Gate:** 232 tests pass (after the fixes), `jochi/check.py` passes with and without `-O`, coverage shows no regressions, and no `.jochi/` or `.ralph/` is left in this repository.
- **README commands, run as written** (in a scratch folder instead of `/tmp/jochi-try`): copy `examples/diamond/`, `git init`, commit, `--dry-run`, and a real run split into `--limit 3` (stopped `limit` at 3 passes) and `--resume` (`complete` at 6 passes). A second `--resume` was refused with `jochi-loop stopped: Run run-001 is already complete`. `.jochi/progress.md` has 6 lines. The audit shows 6 commits, all `jochi run-001 ...`, each touching only its step's `writes` plus `.jochi/`. The README's prerequisites line suggested a `--dry-run` that fails without a `workflow.json` (BUG-020).
- **Real concurrent run:** `examples/diamond/` with `tools/jochi-loop --param topic=lantern --max-workers 2 --limit 12`. It ended `complete` in 6 passes: `roster`; `step_a` and `step_b` together; `reviewer` with a `step_a`-owned `peer_tag` finding; `step_a` alone; `reviewer` passing. A `git worktree list` sampler showed `jochi-run-001-step_a` and `jochi-run-001-step_b` registered at once for about 16 seconds, and passes 2 and 3 share a base commit. State is in `.jochi/`, on branch `jochi/run-001`. The audit shows 6 of 6 commits starting with `jochi run-001 `, none agent-authored. No `jochi-run-*` copies or extra worktrees remained.
- **Setup-guide trial:** a disposable Python project whose tests fail because `src/slugify.py` is missing. Codex was told only to set up jochi-loop following `skills/jochi-setup/SKILL.md` from the checkout, with a note that it could not ask questions. It wrote a one-step `workflow.json` (`writes: src/slugify.py`), a prompt, the guide's check template, and a `.gitignore` for `__pycache__/`, and its `--dry-run` was clean. It could not commit because its sandbox makes `.git` read-only, and it said so. After the files were committed as the user would, the hand-off command ran: `complete` in 1 pass, tests passing, tests untouched, one commit `jochi run-001 implement pass 1 pass`.
- **Guide fixes from the trial:** the agent added the `.gitignore` only after noticing `tests/__pycache__/` appear, which the guide never mentioned (BUG-017). The guide also had no fallback when committing is impossible (BUG-018) and named the repeated stop wrongly (BUG-021). The CLI program name was left as `python3 -m jochi.runner` (BUG-019). All are fixed with regression tests, except BUG-020, which is docs only.
- **Setup-guide rerun after the fixes:** a fresh copy of the same project, with the same instruction. Codex checked `git status --porcelain` after running its check and found only its three setup files. It could not commit, and gave the exact `git add ... && git commit` command, which was run as the user would. The hand-off run ended `complete` in 1 pass, with the tests passing and untouched. It had also protected `tests/**` while adding no `.gitignore`, which was safe only because everything ran with `python3 -B`: a cache created later under a protected path would stop the run as `checks modified`. So the guide now has the agent build a proper `.gitignore` for the project's languages and tools during setup, even when no caches exist yet. Beyond that, keeping `.gitignore` right is the project owner's responsibility.

## Stories

| Story | Depends on |
| --- | --- |
| [STORY-052 · Rename the package and CLI](stories/STORY-052.md) | None |
| [STORY-053 · Rename runtime names and skills](stories/STORY-053.md) | STORY-052 |
| [STORY-054 · Add the agent setup guide](stories/STORY-054.md) | STORY-053 |
| [STORY-055 · Refresh the README and maintainer docs](stories/STORY-055.md) | STORY-054 |
| [STORY-056 · Prove the rename and the setup guide](stories/STORY-056.md) | STORY-055 |

## Bugs

| Bug | Severity | Status |
| --- | --- | --- |
| [BUG-017 · The setup guide never says to gitignore caches that running a check creates](bugs/BUG-017.md) | Medium | Fixed |
| [BUG-018 · The setup guide has no fallback when the agent cannot commit](bugs/BUG-018.md) | Low | Fixed |
| [BUG-019 · The CLI's usage and errors name `python3 -m jochi.runner`, not `jochi-loop`](bugs/BUG-019.md) | Low | Fixed |
| [BUG-020 · The README's prerequisites suggest a `--dry-run` that fails outside a workflow repository](bugs/BUG-020.md) | Low | Fixed |
| [BUG-021 · The setup guide says a repeated stop shows `repeated <step>`; it shows a failure id](bugs/BUG-021.md) | Low | Fixed |
