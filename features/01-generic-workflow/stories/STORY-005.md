# STORY-005 · Enforce protected and writable paths from workflow.json

**Implemented** · Depends on: [STORY-003](STORY-003.md) · [Feature 01](../FEATURE.md)

Protect workflow definitions, checks, and skills from modification while reverting any stray edits outside the active step's declared `writes`.

## Acceptance criteria

- Read `protected` path globs from `workflow.json` and always treat `.ralph/**` in the target repository as protected runner-owned files that an agent pass may never modify.
- If a pass modifies, adds, or deletes any `protected` file or anything under `.ralph/**`, revert all changes from the pass and stop the run immediately with stop reason `checks modified`.
- Allow `blocked.json` at the repository root as a common writable path for every step so an agent can signal a blocker without being reverted by path enforcement.
- If a pass modifies or creates files outside the active step's resolved `writes` globs (and not `blocked.json` or `protected`), revert only those outside paths, log the reverted paths, and add a `paths` finding owned by the active step.
- Remove the Goblin Return `stages.json` receipt special case from `enforce_paths`.
- Use segment-aware path glob matching (`*` matches within a single path segment; `**` matches across nested directories, such as `checks/**` and `out/day-001/*.json`).

## Review case

Stub tests verify: (1) editing a `protected` file reverts all pass edits and halts with `checks modified`, (2) editing `.ralph/state.json` halts with `checks modified`, (3) writing repo-root `blocked.json` is not reverted as a stray path, and (4) editing a file outside `writes` (including a nested file under a single-`*` glob) reverts only the stray file, keeps valid `writes`, and records a `paths` finding.
