# jochi-loop

[![CI](https://github.com/yeevon/jochi-loop/actions/workflows/ci.yml/badge.svg)](https://github.com/yeevon/jochi-loop/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) ![Python 3.10 to 3.15](https://img.shields.io/badge/python-3.10%20to%203.15-blue.svg)

**Run AI coding agents in a loop you can trust: your own check judges each pass, not the agent.**

Coding agents often say a task is done when it isn't. jochi-loop starts a fresh agent session for each pass, limits which files it may touch, runs **your** check, and makes one git commit. The check's exit code decides what happens next: move on, retry, send work back to the step at fault, or stop and ask a person.

It works with any agent CLI (`codex`, `claude`, and `agy` are built in) and needs only git and Python's standard library.

> **Built by AI, directed by a person.** AI coding agents wrote the code, tests, and docs. I set the direction, made the design decisions, and tested it on real projects. [How it was built](#how-it-was-built)

## How it works

You describe the work as a graph of steps in `workflow.json`. Each step has a prompt, the files it may write, and a check.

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

## Results from real runs

**A SQL engine, checked against SQLite.** Agents built a small SQL engine in Python (about 2,300 lines) without using `sqlite3`. A comparison step then ran 1,083 queries through it and SQLite.

| | Queries matching SQLite |
| --- | --- |
| First version, which had passed its own check | 1,074 of 1,083 |
| After one send-back | **1,083 of 1,083** |
| New queries generated afterwards | **13,479 of 13,479** |

A triage step traced the mismatches to one `BETWEEN` bug and sent it back to the engine step. The run took 9 passes and about 25 minutes.

**Reviewers that stop arguing with themselves.** In a website run, one reviewer asked for a layout change and the next, in a fresh session, asked for the opposite. Now each rerun is told what was already decided. Replaying that moment three times each way:

| | Without history | With history |
| --- | --- | --- |
| Reversed the earlier decision | 2 of 3 | **0 of 3** |
| Passes to finish | 1 to 6 | **1** |

It's a small sample from one scenario. The rule was then made stricter: a settled decision is reopened only for a real problem, never for preference.

## What makes it reliable

- **The agent's word never counts.** Only the runner's own check run moves work forward ([D-04](LESSONS.md#d-04--checks-may-write-only-the-runners-check-run-counts)).
- **Agents stay in their lane.** Edits outside a step's declared files are reverted, and touching the checks halts the run.
- **Every pass is on record.** The commit count on a run branch must equal the pass count, so an agent can't commit on its own unnoticed.
- **It stops going in circles.** Repeat detection catches a failure that keeps returning, even in an A, B, A, B cycle ([D-10](LESSONS.md#d-10--a-failure-that-returns-3-times-since-the-step-last-passed-is-a-repeat)), and each step has a pass limit.
- **Parallel steps are isolated.** Each runs in its own git worktree, and only its allowed files are copied back.
- **Runs can be stopped and resumed.** Stopping kills everything a pass started ([D-06](LESSONS.md#d-06--jochi-owns-stopping-ctrl-c-a-closed-terminal-or---stop)), and `--resume` continues, even with a different agent.

## Quick start

You need git, Python 3.10 or newer, Linux or another POSIX system (not Windows), and an agent CLI on your `PATH`.

```bash
git clone https://github.com/yeevon/jochi-loop.git ~/jochi-loop
mkdir /tmp/jochi-try && cp -r ~/jochi-loop/examples/diamond/. /tmp/jochi-try/
cd /tmp/jochi-try && git init -q && git add -A && git commit -qm 'Start from the diamond example'
~/jochi-loop/tools/jochi-loop --param topic=lantern --dry-run   # validate and preview; spends nothing
~/jochi-loop/tools/jochi-loop --param topic=lantern             # run (spends agent quota)
```

To use it in your own project, ask your agent to "set up jochi-loop in this project, following `skills/jochi-setup/SKILL.md`", or write `workflow.json` yourself from the [reference](docs/reference.md#workflowjson).

## How it was built

AI agents worked story by story from written specs, under the standards in [AGENTS.md](AGENTS.md). The result is about 3,100 lines of Python with over 300 tests.

Trying it on real projects drove much of the design. Those trials surfaced 26 issues, logged in the [live-test record](features/live-test-observations/README.md). The reasoning behind the main design choices is in [LESSONS.md](LESSONS.md).

## Documentation

- [Reference](docs/reference.md): the CLI, `workflow.json`, findings, concurrency, and stop reasons
- [Examples](examples/): a linear workflow and one with parallel steps and a reviewer
- [Lessons and decisions](LESSONS.md) and [feature history](features/README.md)
- [Development](AGENTS.md): code standards, modules, and how to run the tests

## License

[MIT](LICENSE)
