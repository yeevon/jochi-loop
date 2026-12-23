# jochi-loop

[![CI](https://github.com/yeevon/jochi-loop/actions/workflows/ci.yml/badge.svg)](https://github.com/yeevon/jochi-loop/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) ![Python 3.10 to 3.15](https://img.shields.io/badge/python-3.10%20to%203.15-blue.svg)

**Run AI coding agents in a loop you can trust: each pass is judged by your own check, not by the agent.**

Coding agents often say a task is done when it isn't. Running an agent over and over with a fresh session each time (the [Ralph loop](https://ghuntley.com/ralph/)) helps, but a plain loop can't tell real progress from a confident claim, can't send work back to an earlier step, and leaves no clear record of what changed.

jochi-loop is a workflow runner for that loop. You describe the work as a graph of steps in `workflow.json`. For each pass it starts a fresh agent session, enforces which files that step may touch, runs **your** check command, and makes one git commit. The check's exit code alone decides what happens next: retry the step, move on, send work back to the earlier step at fault, or stop and ask a person.

It knows nothing about your domain: its only contract with your repository is `workflow.json`, your prompts and checks, and the agent configuration. Run state lives in your repository under `.jochi/`, committed on the run branch. Python standard library only. Works with any agent CLI; `codex`, `claude`, and `agy` entries are built in.

## How it works

```mermaid
flowchart LR
    A[Next ready step] --> B[Fresh agent session<br>or command step]
    B --> C[Enforce writes<br>and protected paths]
    C --> D[Run the step's check]
    D --> E[One commit per pass]
    E --> F{Check result}
    F -- exit 0 --> A
    F -- own findings --> B
    F -- an earlier step's fault --> G[Rerun that step,<br>reset the steps after it]
    G --> A
    F -- same failure again,<br>blocked, or limit --> H[Stop with a reason<br>and how to continue]
```

## Features

- **External verification.** The check command's exit code is the only judge; findings are JSON with an owner and a reason, shown to the next pass.
- **A graph of steps.** `after` dependencies, a reviewer step that can send work back to the step at fault, and command steps for mechanical work.
- **Path enforcement.** Each step may change only its declared `writes`; edits elsewhere are reverted, and touching a protected path (such as the checks themselves) halts the run.
- **An auditable record.** One commit per pass on a `jochi/<run_id>` branch, a one-line progress log, and run state saved atomically, so any run can be inspected and resumed, even with a different agent.
- **Bounded cost.** A per-step pass limit, and repeat detection that stops a run going in circles and says why.
- **Concurrency.** Independent steps can run at the same time, each in its own git worktree, with changes attributed to the step that made them.
- **Clean stopping.** Ctrl-C, closing the terminal, or `--stop` kill the running pass and everything it started, and put the tree back to the last recorded pass.

## Quick start

**Requirements:** git, Python 3.10 or newer (standard library only; CI runs the suite on 3.10 to 3.15), Linux or another POSIX system (it relies on process groups, so Windows is not supported), and an agent CLI on your `PATH`.

```bash
git clone https://github.com/yeevon/jochi-loop.git ~/jochi-loop
mkdir /tmp/jochi-try && cp -r ~/jochi-loop/examples/diamond/. /tmp/jochi-try/
cd /tmp/jochi-try && git init -q && git add -A && git commit -qm 'Start from the diamond example'
~/jochi-loop/tools/jochi-loop --param topic=lantern --dry-run   # validate and preview; spends nothing
~/jochi-loop/tools/jochi-loop --param topic=lantern             # run (spends agent quota)
```

`examples/diamond/` has one root step, two parallel specialists, and a reviewer that can send work back to either; `examples/two-step/` is a linear example.

To use it in your own project, write `workflow.json`, a prompt per step, and a check per step ([reference](docs/reference.md#workflowjson)), or ask your agent to "set up jochi-loop in this project, following `skills/jochi-setup/SKILL.md`". `--dry-run --run-checks` runs every check once before you spend any quota. Continue a stopped run with `tools/jochi-loop --resume`.

## What a run looks like

A `workflow.json` step names its prompt, the files it may write, and its check:

```json
{
  "id": "summary",
  "after": ["spec"],
  "prompt": "prompts/summary.md",
  "writes": ["out/{item}/summary.md"],
  "check": "python3 checks/check_summary.py out/{item}/spec.json out/{item}/summary.md"
}
```

A check that fails prints findings; an owner naming an earlier step sends the work back there:

```json
[{"owner": "spec", "check": "claims", "reason": "Claim 3 is not in the source"}]
```

In this example run, `step1` failed its own check, then passed, and was later sent back once by `step2`'s check. `.jochi/progress.md` gets one line per pass:

```
- 2026-12-23T06:00:08+00:00 · run-001 · agent codex · step step1 · pass 1 · attempt 1 · check exit 1 · failure 61f80066b8d7 · base 22b465bb21a2
- 2026-12-23T06:00:08+00:00 · run-001 · agent codex · step step1 · pass 2 · attempt 2 · check exit 0 · failure none · base ff08cdc97104
- 2026-12-23T06:00:08+00:00 · run-001 · agent codex · step step2 · pass 3 · attempt 1 · check exit 1 · failure dc811102389b · base 908a6be3f230
- 2026-12-23T06:00:08+00:00 · run-001 · agent codex · step step1 · pass 4 · attempt 3 · check exit 0 · failure none · base abfbd9e11f92
- 2026-12-23T06:00:08+00:00 · run-001 · agent codex · step step2 · pass 5 · attempt 2 · check exit 0 · failure none · base 466e104531e0
```

and the run ends with:

```
Stopped: complete · run-001 · step complete · loop 3 · 5 passes
On branch jochi/run-001. To return: git switch main
```

## Engineering highlights

- **The agent's word never counts.** Only the check's exit code moves a run forward. An agent that runs the check itself goes through `--run-check`, which undoes whatever the check wrote, so only the runner's own check run is recorded ([D-04](LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts)).
- **One fixed owner rule.** A finding's owner is the active step, one of its ancestors (which is rerun), or a label on the active step; naming a later step halts the run as a broken check. Authors configure nothing ([D-03](LESSONS.md#d-03--jochi-owns-the-owner-rule), [D-05](LESSONS.md#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace)).
- **An audit you can check.** Every commit on a run branch starts with `jochi <run_id> `, and their count equals the pass count; the test suite checks this on every run, so an agent committing on its own can't go unnoticed.
- **Repeat detection that catches cycles.** A run stops when the same failure comes back twice in a row, or three times for one step since it last passed, which catches a reviewer cycling A, B, A, B ([D-10](LESSONS.md#d-10--a-failure-that-returns-3-times-since-the-step-last-passed-is-a-repeat)).
- **Stopping kills everything.** Agents and checks run in their own process groups with timeouts, so a stop or timeout takes down every process they started ([D-06](LESSONS.md#d-06--jochi-owns-stopping-ctrl-c-a-closed-terminal-or---stop), [D-07](LESSONS.md#d-07--checks-have-their-own-timeout)).
- **Isolation with attribution.** Concurrent steps run in temporary git worktrees; only each step's own allowed files are copied back, and a change to the main tree during a batch stops the run rather than being blamed on the wrong step.
- **Works inside agent sandboxes.** The undo behind `--run-check` writes files directly, not through git, so it works when the agent's sandbox makes `.git` read-only.
- **Crash-safe state.** State is written atomically after every pass, and a run killed mid-pass is recovered by discarding uncommitted files and resuming.

## Real-world use

jochi-loop was tried on a nine-step content pipeline in a separate project: five producing stages, each followed by an independent review step that could send work back. The trial surfaced 25 issues, from a check's own receipts being flagged as illegal edits to a reviewer and a producer cycling without converging. Each was fixed with a regression test and, where it changed the design, a written decision. Real runs took the pipeline through independent review of its first stages with one agent at a time; concurrent steps are covered by the test suite but have not yet been run at scale. The log is in [features/live-test-observations/](features/live-test-observations/README.md), and the lessons and decisions in [LESSONS.md](LESSONS.md).

## How it was built

Story by story, with AI coding agents working under a written spec: each feature has a plan, stories, and bug reports with regression tests in [features/](features/README.md), and agents follow the standards in [AGENTS.md](AGENTS.md). The runner is about 3,000 lines of standard-library Python, covered by over 300 tests.

## Documentation

- [Reference](docs/reference.md): stop reasons, CLI, `workflow.json`, the findings contract, concurrency, `agents.json`.
- [Setup guide for agents](skills/jochi-setup/SKILL.md) and the [pass guide](skills/jochi-pass/SKILL.md) every pass follows.
- [Lessons and decisions](LESSONS.md), [feature history](features/README.md).

## Development

```bash
python3 -B -m unittest discover -v   # tests
python3 -B jochi/check.py            # same suite via the gate command
python3 -O -B jochi/check.py         # again with assertions stripped
python3 -B dev/coverage.py           # stdlib line coverage; --save/--compare for baselines
```

Maintainer standards and the testing, refactoring, and review skills are in [AGENTS.md](AGENTS.md).

Modules (`workflow` is the base; `runner` is the top):

| Module | Responsibility |
| --- | --- |
| `jochi/workflow.py` | Load, validate, and resolve `workflow.json`; parameters and globs |
| `jochi/agents.py` | Load, validate, and render `agents.json` |
| `jochi/processes.py` | Process groups: timeouts, cancellation, and killing everything a command started |
| `jochi/workspace.py` | Git operations, change detection, path enforcement, working copies, blockers, upstream reports, the undo behind `--run-check` |
| `jochi/checks.py` | Check execution, findings contract, failure ids |
| `jochi/state.py` | `.jochi/` paths, persistence, scheduling, validation, pass transitions |
| `jochi/runner.py` | `Runner` orchestration and the CLI |
| `jochi/check.py` | The gate command: runs the test modules listed in `jochi/requirements.json` |

## License

[MIT](LICENSE)
