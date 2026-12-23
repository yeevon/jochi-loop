# Jochi Loop — Features

Jochi Loop is a standalone, generic, agent-agnostic workflow runner evolved from the external `ralph` runner in `goblin-return-rpg`. The project was renamed from `ralph` to `jochi` in [Feature 05](05-rename-and-docs/FEATURE.md); Features 01 to 04 keep the old names (`ralph/`, `tools/ralph`, `.ralph/`) as history of what was built.

See [story-pipeline-design.md](../design/story-pipeline-design.md) for the overall redesign context, [IDEAS.md](IDEAS.md) for deferred enhancements, [backlog/README.md](backlog/README.md) for watchlist items to address only if real failures occur, and [live-test-observations/README.md](live-test-observations/README.md) for issues observed in live tests.

## Build order

Each feature must pass its automated suite and be proven on a real agent run before starting the next feature. Moving forward, every automated run test and every real test run must validate `git log --format=%s <base>..HEAD` on the `jochi/<run_id>` branch and confirm every commit is a runner commit (`jochi <run_id> ...`) matching the pass count — any non-runner commit is a silent failure (an agent committed on its own, which can bypass `git status` path checks).

| # | Feature | Depends on | Status |
| --- | --- | --- | --- |
| 01 | [Generic workflow runner](01-generic-workflow/FEATURE.md) | None | Implemented |
| 02 | [Agent-agnostic execution and cross-agent resume](02-agent-agnostic/FEATURE.md) | 01 | Implemented |
| 03 | [DAG scheduling and cross-step retriggering](03-dag-retrigger/FEATURE.md) | 02 | Implemented |
| 03.1 | [Maintainer skills, gap coverage, and refactor](03.1-refactor-cleanup/FEATURE.md) | 03 | Implemented |
| 04 | [Concurrent execution with isolated working copies](04-concurrent-isolation/FEATURE.md) | 03.1 | Implemented |
| 05 | [Rename to jochi and refresh the docs](05-rename-and-docs/FEATURE.md) | 04 | Implemented |
| — | [Live-test fixes F-01 to F-22](live-test-observations/README.md) (trial on a real target repo) | 05 | Implemented |
| 06 | [Quick run with a task and a plain check command](06-quick-run/FEATURE.md) | 05 | Proposed |
| 07 | [Layered settings and agent defaults](07-settings-agent-defaults/FEATURE.md) | 06 | Proposed |
| 08 | [`jochi-loop init` starter workflows](08-init-scaffold/FEATURE.md) (optional) | 07 | Proposed |
| 09 | [Public release and portfolio readiness](09-public-release/FEATURE.md) | 05 | In progress |

## Guiding decisions

- **Names (Feature 05):** CLI `tools/jochi-loop`; package `jochi/`; state in `.jochi/`; run branches `jochi/<run_id>`; commit subjects `jochi <run_id> <step> pass <n> <outcome>`; working copies `jochi-<run_id>-<step>-*`; errors `jochi-loop stopped:`; product skills `skills/jochi-pass/` and `skills/jochi-setup/`. No compatibility layer; the full table is in [Feature 05](05-rename-and-docs/FEATURE.md).
- **Target repo owns run state and logs:** Runner state and logs live inside the target repository under `.jochi/` (`.jochi/state.json`, `.jochi/progress.md`, `.jochi/runs/<run_id>/pass-NN.md`), committed on that repo's `jochi/<run_id>` branch. `jochi-loop` itself stores no runtime state.
- **One agent per run for initial setup:** All steps in a run use the same configured agent. Per-step model/tier routing (such as Carbon for coder and Neon for reviewer) is deferred to [I-001](IDEAS.md#i-001--per-step-model-or-tier-routing).
- **Option 2 concurrency isolation:** Concurrent steps run in isolated working copies rather than sharing one working tree, so stray edits are attributable and never reach the main tree.
- **Domain-agnostic boundary:** `jochi-loop` knows nothing about stories, days, characters, or games. Its only contract with any target project is `workflow.json` and the agent configuration.
- **No backwards compatibility with Goblin Return archives:** Old revisions and story-specific scripts stay in `goblin-return-rpg`.
