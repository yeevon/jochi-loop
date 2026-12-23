# AGENTS.md

`jochi-loop` is a standalone, generic workflow runner (`jochi/`, CLI `tools/jochi-loop`). It starts one fresh agent session per pass and decides continuation from external checks. Its only contract with a target repo is `workflow.json` plus agent configuration (`agents.json`). It knows nothing about stories, games, or any other domain.

Feature, story, and bug docs live in `features/` (index: `features/README.md`). The README is the overview; the full user contract is in `docs/reference.md`. Keep both in step with behavior changes.

## Code standards
- Standard library only. No new dependencies.
- Single-quoted strings.
- Strict JSON via `loads_json`/`load_json` (duplicate keys rejected).
- State and progress writes are atomic.
- User-facing errors raise `Stop`. No silent catches.
- Clear names over comments; comment the why.

## Neutrality
- `jochi/`, `skills/jochi-pass/`, and `skills/jochi-setup/` contain no vendor or agent product names, domain terms, or hard-coded agent flags.
- Never create `.agents/` (asserted by `tests/test_agents.py`).
- `dev/skills/` is for maintainers of this repo; `skills/jochi-pass/` (one pass) and `skills/jochi-setup/` (setting up a target repo) are the product skills used by target repos. Keep them separate.

## Workflow rules
- Build for the current story only. Do not start the next story or feature early.
- `features/backlog/WATCH-*` items are addressed only when their trigger occurs in a real failure.
- Every run test and every real run audits `git log --format=%s <base>..<branch>`: each commit on `jochi/<run_id>` starts with `jochi <run_id> `, and the count matches the pass count.
- Defects found become `BUG-NNN` docs under the owning feature, with a regression test.

## Verification
Run all before calling work done; each must pass and leave no `.jochi/` in this repo:

```
python3 -B -m unittest discover -v
python3 -B jochi/check.py
python3 -O -B jochi/check.py
python3 -B dev/coverage.py            # add --compare dev/coverage-baseline.json when it exists
```

## Maintainer skills

| Skill | Use when |
| --- | --- |
| [dev/skills/testing/SKILL.md](dev/skills/testing/SKILL.md) | Adding or changing tests, harness use, regression tests for bugs |
| [dev/skills/refactoring/SKILL.md](dev/skills/refactoring/SKILL.md) | Moving or removing code without changing behavior |
| [dev/skills/review/SKILL.md](dev/skills/review/SKILL.md) | Reviewing any diff that touches `jochi/` |
