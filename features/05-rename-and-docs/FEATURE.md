# Feature 05 · Rename to jochi and refresh the docs

**Proposed** · Depends on: [Feature 04](../04-concurrent-isolation/FEATURE.md) · [Feature index](../README.md)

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
