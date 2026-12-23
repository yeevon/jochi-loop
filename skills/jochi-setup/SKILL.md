---
name: jochi-setup
description: Use when the user asks to set up jochi-loop in their project, turning their goal into a workflow.json, prompts, and check scripts that pass tools/jochi-loop --dry-run.
---

# Set up jochi-loop in a project

jochi-loop runs a workflow of steps. Each pass starts a fresh agent session for one step, then runs that step's external `check` command, and the check alone decides whether to retry, advance, send work back to an upstream step, or stop. Your job here is to write the files that describe the user's work, not to run it.

Do this only in the user's target project, from a normal session. Never run setup from inside a jochi-loop pass.

## 1. Gather inputs

Read the repository first (README, layout, test commands). Ask the user only what the repository cannot answer, in one message:

- the goal: what finished work looks like;
- the steps: the pieces of work, and which depend on which;
- each step's output files;
- how each output is verified: an existing test command, or a new check you will write;
- which agent CLI they use (only if step 2 of the procedure finds none or several).

## 2. Procedure

Each step ends with a command that proves it. Do not move on until it passes.

1. **Prerequisites.** Verify: `git rev-parse --verify HEAD` (at least one commit) and `git status --porcelain` (empty output: a clean tree); `python3 --version`; the jochi-loop checkout's path (ask if unknown; `<checkout>/tools/jochi-loop` must be executable). Find installed agents by reading `<checkout>/jochi/agents.json` and running `command -v <executable>` for each entry's first `command` item. If none is installed, add `agents.json` at the repository root with an entry for the user's CLI (`command` list with the executable first, optional `cwd`; placeholders `{workdir}`, `{prompt}`, `{prompt_file}`, `{message_file}`; with neither `{prompt}` nor `{prompt_file}` the prompt goes to stdin) and a `default_agent`. Verify with `<checkout>/tools/jochi-loop --dry-run`. An agent whose sandbox makes `.git` read-only is fine: the runner commits outside the agent session, and the check form in the prompt needs no write to `.git`.
2. **Shape.** Choose one step; a linear chain (each step lists the previous in `after`); or a graph, where a reviewer step's check can report a fault owned by an upstream step so the runner sends work back to it. Prefer the smallest shape that fits.
3. **`workflow.json`** at the repository root, from the template below. Keys: `parameters` (names supplied with `--param`), `protected`, and `steps`, each with `id` (no whitespace), `prompt`, `writes`, `check`, and optionally `after`. When several steps write the same paths (a shared log, notes), name them once in a top-level `write_groups` object and list `"@name"` in those steps' `writes`; do not give a group to steps that should not write those paths. When several steps differ only by a value (the same instructions for part 1, part 2 and so on), give them one shared prompt file and a per-step `vars` object such as `{"part": "1"}`, used as `{part}` like a parameter. When a value follows from another parameter (a file looked up from an ID), do not ask the user to pass both: add it to a top-level `computed` object as a shell command that prints the value on one line. A step that only runs a command (setup that later steps need, or a mechanical step such as sealing a baseline) uses `run` with a shell command instead of `prompt`, needs no prompt file, and may leave out `check`; make the steps that need it list it in `after`. Verify: `python3 -c "import json; json.load(open('workflow.json'))"`.
4. **Prompts.** One file per step under `prompts/` (or one shared file for steps that differ only by their `vars`), describing only that step's output: what to produce, the exact format, and the constraints. State no pass counts and no git instructions; the runner adds the paths, findings, and check command itself.
5. **Checks.** One script per step under `checks/`, following the findings contract below. Run each by hand on a good and a bad input and confirm exit codes and output. Make sure the repository's `.gitignore` covers the caches, build output, dependency folders, and local environment files of the project's languages and tools (for example `__pycache__/` and `.pytest_cache/` for Python, `node_modules/` and `dist/` for Node), even if none exist yet: an agent in a later pass may create them, and one created under a protected path stops the run as `checks modified`. Then run `git status --porcelain`: anything new that is not a step's output (caches and build artifacts such as `__pycache__/`, `.pytest_cache/`, `node_modules/`) must be added to `.gitignore`, because an untracked file outside a step's `writes` fails that step's pass with a `paths` finding. Rerun until the only changes are your setup files.
6. **Dry run.** `<checkout>/tools/jochi-loop --dry-run --run-checks` with the same `--param KEY=VALUE` values the user will use (add `--max-workers N` if they will). It runs every check once and undoes its writes; on a fresh tree checks are expected to fail with findings, but any line marked `problem` (a crash, a timeout, or an owner a real run would halt on) must be fixed. Repeat steps 3 to 5 until it exits `0`.
7. **Commit** the setup files (`workflow.json`, `prompts/`, `checks/`, `.gitignore` if changed, and `agents.json` if added), because a run refuses a dirty tree. Verify: `git status --porcelain` prints nothing. If you cannot commit (for example, your session cannot write to `.git`), do not work around it: list the files and give the user the exact command, such as `git add workflow.json prompts checks .gitignore && git commit -m 'Set up jochi-loop'`.

## 3. Templates

`workflow.json`: two steps, the second after the first. `protected` always lists `checks/**`, `prompts/**`, and `workflow.json`, so an agent cannot weaken its own checks.

```json
{
  "parameters": ["module"],
  "protected": ["checks/**", "prompts/**", "workflow.json"],
  "steps": [
    {
      "id": "implement",
      "prompt": "prompts/implement.md",
      "writes": ["src/{module}.py"],
      "check": "python3 checks/check_tests.py implement python3 -B -m unittest discover"
    },
    {
      "id": "docs",
      "after": ["implement"],
      "prompt": "prompts/docs.md",
      "writes": ["docs/{module}.md"],
      "check": "python3 checks/check_docs.py docs/{module}.md"
    }
  ]
}
```

Prompt (`prompts/implement.md`). Placeholders such as `{module}` are substituted; every placeholder must be a declared parameter, a computed parameter, or one of the step's `vars`.

```markdown
# Implement {module}

Create `src/{module}.py` so that the existing tests for `{module}` pass.
Keep to the standard library. Do not edit tests.
```

Check script wrapping an existing test command (`checks/check_tests.py`). Usage: `python3 checks/check_tests.py <owner step id> <command...>`. On failure it reports one finding owned by that step with the tail of the output as `reason` and no `check` name. Failure identity is `(owner, check)`, or `(owner, reason)` when there is no `check`, and the same identity repeating stops the run as `repeated`; leaving `check` out lets the identity change as the output changes, so a failure the agent is fixing does not stop the run after two tries.

```python
import json
import subprocess
import sys

TAIL_LINES = 40


def main():
    owner, command = sys.argv[1], sys.argv[2:]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps([{'owner': owner, 'reason': f'Could not run {command!r}: {exc}'}]))
        return 1
    if result.returncode == 0:
        return 0
    tail = (result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:]
    print(json.dumps([{'owner': owner, 'reason': '\n'.join(tail) or f'Exit code {result.returncode}'}]))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
```

## 4. Findings contract

A check's exit code is authoritative: `0` passes. Otherwise it prints a JSON list on stdout, each item an object:

- `owner` (optional): the step id that must fix it, either the active step or one of its ancestors. Naming a sibling or downstream step id halts the run. Any name that is not a step id (such as the reporting tool), or no `owner`, assigns the finding to the active step and keeps the name as a label. An owner is a single token: leading and trailing whitespace is trimmed, whitespace inside it halts the run with `check contract`, and names are case-sensitive (`step_a` and `Step_A` differ). A tool name with spaces must be joined, for example `source-coverage`, not `source coverage`.
- `reason` (required): what is wrong, written so the next pass can act on it.
- `check` (optional): a stable name for a defect that always looks the same, such as `missing-file`. Use it for structural defects, not for wrapped test output.

Output that is empty, not JSON, or malformed is itself reported as a failure.

Prefer a command step (`run`) for work that is not checking, such as creating a folder's first file or sealing a baseline; a check may also write files, such as a receipt. Only the runner's own check run keeps them; they are committed with the pass and need no `writes` entry. When the agent runs the check during its pass, the prompt has it use `tools/jochi-loop --run-check`, which undoes the check's writes.

## 5. Rules

- Steps that may run at the same time (neither is an ancestor of the other) need disjoint `writes`; globs differing only in a wildcard segment count as overlapping.
- Outputs must not be gitignored: ignored files are not committed and not copied back from a working copy.
- Everything else a pass can create (caches, build output, dependencies) must be gitignored, or it fails the pass as a change outside `writes`, or halts the run under a protected path.
- A check that finds an upstream step's fault uses that step's id as `owner`, so the runner retriggers it. The check can read the valid ids from `JOCHI_STEP` and `JOCHI_ANCESTORS` (a JSON list) in its environment; both are set whether the runner or the agent runs the check.
- A check that wraps an existing tool can pass the tool's own owner names through unchanged; they become labels on the active step. Labels are single tokens, so join any name that has spaces with `-` or `_`.
- Never weaken, skip, or loosen a check to make a dry run or a run pass. Fix the prompt or the output.
- Keep every check, prompt, and the workflow file under `protected`.

## 6. Common mistakes

| Symptom | Cause and fix |
| --- | --- |
| The run refuses to start, naming uncommitted files | Dirty tree. Commit or discard the files, then rerun. |
| An error naming an unknown `{param}` | A placeholder is not in `parameters`, `computed`, or the step's `vars`. Declare it, or remove the braces. |
| Refusal naming two steps and their `writes` | Overlapping `writes` between steps that can run together. Make the paths disjoint or add an `after` link. |
| A `check-output` finding or a `check contract` stop | The check printed non-JSON, named a sibling or downstream step id as `owner`, or used an owner with whitespace inside it. Print only a JSON list of `{owner, check, reason}`, name only the active step or an ancestor (see `JOCHI_ANCESTORS`) when routing by step id, and join words in other owner names with `_` or `-`. |
| A finding meant for an ancestor shows up as a label on the active step | The owner does not match the step id exactly (names are case-sensitive). Copy the id from `JOCHI_ANCESTORS`. |
| A `checks modified` stop | The step's agent needed to edit a protected path. Move what it must change out of `protected`, or into `writes`. |
| `repeated <id>` (`<id>` is a failure hash) | The same failure identity, `(owner, check)` or `(owner, reason)`, came back twice in a row, or 3 times for one step since it last passed. Drop the `check` name for failures whose text changes, or fix the cause. |
| A `paths` finding names a file your check writes (a receipt or a baseline) | The agent ran the bare check command instead of the `tools/jochi-loop --run-check` form the prompt shows. Do not add the file to `writes`; check that the prompt file does not tell the agent to run the check another way. |
| Every pass fails with a `paths` finding naming cache or build files | Running the check or tests creates untracked files outside `writes`. Add them to `.gitignore` and commit it. |

## 7. Hand-off

Give the user the exact command, for example `<checkout>/tools/jochi-loop --param module=parser`, preceded by the commit command from step 7 if you could not commit, and stop. Mention that `--limit N` caps each step's passes (default 20), and suggest a lower value when they run steps concurrently, for example `--limit 6` with `--max-workers 3`; the choice is theirs. Tell them how to stop it: Ctrl-C, closing the terminal, or `<checkout>/tools/jochi-loop --stop` from another terminal; each cancels the running pass, and `--resume` continues. Other ways of killing the run are not supported. When the run ends the repository stays on its `jochi/<run_id>` branch; the last line gives the command to switch back, and they should switch back before committing other work or starting a new run. Never start a real run without the user's go-ahead, because each pass spends their agent quota.
