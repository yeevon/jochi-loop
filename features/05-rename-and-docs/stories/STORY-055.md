# STORY-055 · Refresh the README and maintainer docs

**Implemented** · Depends on: [STORY-054](STORY-054.md) · [Feature 05](../FEATURE.md)

Bring `README.md` and the feature index up to date with the new names, and make the first run quick for people. Point people who want their agent to do the setup at the setup guide.

## Acceptance criteria

- **Origin note:** one short paragraph near the top giving the Ralph loop a nod as where the project started (a fresh agent session per pass, with an external check deciding), and saying what jochi-loop adds.
- **New names throughout:** `tools/jochi-loop`, `.jochi/`, `jochi/<run_id>`, `jochi <run_id> ...`, `jochi-loop stopped:`. The "(The package and CLI keep the name `ralph`.)" aside is removed.
- **Quick start, rewritten:**
  - Prerequisites: git, Python 3 (standard library only; state the version it was verified on, not a minimum), and an agent CLI on `PATH`.
  - "Try the example": copy `examples/diamond/` into a new repository, commit, `--dry-run`, run, read `.jochi/progress.md`. Use the example's actual parameter (`topic`); the current quick start's `--param item=lantern` only fits `examples/two-step/`.
  - "Set it up in your project": write the files by hand (link to the `workflow.json` section), or ask your agent to follow `skills/jochi-setup/SKILL.md`.
- **New section, "Stop reasons and what to do":** a table with what each reason means and how to continue:
  - `complete`
  - `limit` (resume with a higher `--limit`)
  - `repeated <id>` (fix the cause, then resume; failure memory resets)
  - `blocked` (resolve, remove `blocked.json`, commit, resume)
  - `checks modified`
  - `check contract`
  - `main tree modified`
  - leftover uncommitted files after a killed run
- **`agents.json` section:** lists the bundled agents and which is the default, and says that `{workdir}` is the repository root, or the step's working copy when `--max-workers` is above 1.
- **`features/README.md`:**
  - a note that the project was renamed from `ralph` in Feature 05, and that Features 01 to 04 keep the old names as history;
  - the "Keep `ralph` naming" guiding decision is replaced by one that records the naming table;
  - the intro sentence about `ralph` naming is updated.
- Every command in the README is run once as written (in a disposable repository where needed), and the docs match the output.

## Review case

A reader with only the README can go from a fresh clone to a completed example run. Every command shown was executed.
