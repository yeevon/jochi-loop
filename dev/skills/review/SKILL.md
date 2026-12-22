---
name: review
description: Review a jochi-loop diff against the guard inventory the runner must never lose, plus structure and neutrality checks.
---

# Reviewing jochi-loop diffs

Use on any diff touching `jochi/`, and for the full `git diff main...HEAD` audit at the end of a refactor. Also run any automated code-review command your tooling offers on the same diff.

## Guard inventory
Tick each item against the diff. A removed or weakened guard is a blocking finding unless a test-proven duplicate remains.

- [ ] Dirty-tree refusal before any run.
- [ ] Protected-path halt (`checks modified`), including `.jochi/**`, with full revert.
- [ ] Outside-`writes` revert and `paths` finding; rename/copy original paths included in change detection.
- [ ] `blocked.json` validation and revert of invalid blockers; resume refusal while `blocked.json` exists, both before and after the branch switch.
- [ ] Check-output contract (`check-output` finding), `id` alias, owner validation, and `check contract` halt.
- [ ] Repeated-failure stops (self, tainted pass, cross-step ping-pong) and resume memory reset.
- [ ] Pass limit checked before any branch switch on resume.
- [ ] Workflow, params, and agent conflict checks, and state-file validation on resume.
- [ ] Runner commit per pass with subject `jochi <run_id> <step> pass <n> <outcome>`.
- [ ] Agent and check timeouts; executable and `cwd` validation.
- [ ] Every CLI flag: `--workflow`, `--param`, `--agent`, `--agents`, `--resume`, `--dry-run`, `--limit`, `--max-workers`, `--timeout`.
- [ ] Concurrent execution (`--max-workers` above 1): overlapping-`writes` refusal before pass 0 and in `--dry-run`; per-copy protected halt that copies nothing back; main-tree inspection after dispatch, covering edits, `HEAD` movement, and branch switches (`main tree modified`); gitignored-output refusal before pass 0 and a not-copied-back notice (never a halt) after a session; `jochi-*`-only worktree cleanup with no bare `git worktree prune`; copy-back allowlist (only the step's `writes` plus `blocked.json`, never `..` or absolute paths); working-copy cleanup on pass, failure, timeout, error, and interrupt, plus pruning at start; in-order result application with `superseded` and `discarded` outcomes and first-stop-wins (a halt replaces an earlier `repeated`); worker threads never touch state, `.jochi/`, the main tree, or `out`.

## Review dimensions
- Module boundaries and import graph (acyclic, `workflow` at the base).
- Duplication.
- Stdlib only.
- Domain and vendor neutrality in `jochi/` and `skills/jochi-pass/`.
- Docstrings and comments explain why, not what.
- Tests cover the changed paths.
- `dev/coverage.py --compare` result.

## Finding format
One line per finding:

`severity | file:line | problem | impact | fix`

Severity is `blocking`, `major`, or `nit`.
