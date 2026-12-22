# STORY-051 · Prove Feature 04 on a real concurrent diamond run

**Implemented** · Depends on: [STORY-050](STORY-050.md) · [Feature 04](../FEATURE.md)

Prove concurrent execution in isolated working copies end to end on a real agent before Feature 04 is called done.

## Acceptance criteria

- Copy `examples/diamond/` into a disposable target git repository and commit the initial files.
- `tools/ralph --param topic=lantern --max-workers 2 --dry-run` shows `Max workers: 2` and `step_a`, `step_b` as a concurrent group.
- `tools/ralph --param topic=lantern --max-workers 2 --limit 12` on a real configured agent (only with the user's go-ahead, since it spends their quota):
  - pass 1 `roster`; passes 2 and 3 `step_a` and `step_b`, run concurrently in separate working copies (each pass message and the agent's `{workdir}` show distinct copy paths, and their session times overlap);
  - `reviewer` flags the `step_a`-owned `peer_tag` finding, `step_a` alone is retriggered, and `reviewer` then passes (the expected 6 passes; more are acceptable only if every extra pass is explained by recorded findings).
- In the disposable repo:
  - manual audit of `git log --format=%s <base>..ralph/run-001`: every commit starts with `ralph run-001 `, the count equals `state['passes']`, and zero agent-authored commits exist;
  - each commit touches only its step's `writes` plus `.ralph/`;
  - `.ralph/state.json` ends `complete` with every step `passed`, and `step_b` has exactly one attempt;
  - `git worktree list` shows only the main tree, and no `ralph-*` directories remain in the temp dir.
- `jochi-loop` itself stays clean (no `.ralph/`), and the full verification gate passes.
- Record the run in [Feature 04](../FEATURE.md) and mark STORY-046 to STORY-051 and Feature 04 `Implemented` there and in [features/README.md](../../README.md).

## Review case

Inspect the disposable repo's `git log`, `git worktree list`, `.ralph/state.json`, `.ralph/progress.md`, `.ralph/runs/run-001/pass-*.md`, and `out/lantern/` outputs.
