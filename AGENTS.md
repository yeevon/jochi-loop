# AGENTS.md

`jochi-loop` is a standalone, generic workflow runner (`ralph/`, CLI `tools/ralph`). It starts one fresh agent session per pass and decides continuation from external checks. Its only contract with a target repo is `workflow.json` plus agent configuration (`agents.json`). It knows nothing about stories, games, or any other domain.

Feature, story, and bug docs live in `features/` (index: `features/README.md`).

## Code standards
- Standard library only. No new dependencies.
- Single-quoted strings.
- Strict JSON via `loads_json`/`load_json` (duplicate keys rejected).
- State and progress writes are atomic.
- User-facing errors raise `Stop`. No silent catches.
- Clear names over comments; comment the why.

## Neutrality
- `ralph/` and `skills/ralph-loop/` contain no vendor or agent product names, domain terms, or hard-coded agent flags.
- Never create `.agents/` (asserted by `tests/test_agents.py`).
- `dev/skills/` is for maintainers of this repo; `skills/ralph-loop/` is the product skill used by target repos. Keep them separate.

## Workflow rules
- Build for the current story only. Do not start the next story or feature early.
- `features/backlog/WATCH-*` items are addressed only when their trigger occurs in a real failure.
- Every run test and every real run audits `git log --format=%s <base>..<branch>`: each commit on `ralph/<run_id>` starts with `ralph <run_id> `, and the count matches the pass count.
- Defects found become `BUG-NNN` docs under the owning feature, with a regression test.

## Verification
Run all before calling work done; each must pass and leave no `.ralph/` in this repo:

```
python3 -B -m unittest discover -v
python3 -B ralph/check.py
python3 -O -B ralph/check.py
python3 -B dev/coverage.py            # add --compare dev/coverage-baseline.json when it exists
```

## Maintainer skills

| Skill | Use when |
| --- | --- |
| [dev/skills/testing/SKILL.md](dev/skills/testing/SKILL.md) | Adding or changing tests, harness use, regression tests for bugs |
| [dev/skills/refactoring/SKILL.md](dev/skills/refactoring/SKILL.md) | Moving or removing code without changing behavior |
| [dev/skills/review/SKILL.md](dev/skills/review/SKILL.md) | Reviewing any diff that touches `ralph/` |
