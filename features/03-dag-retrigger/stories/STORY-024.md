# STORY-024 · Add diamond workflow example and declare `after` in two-step example

**Implemented** · Depends on: [STORY-023](STORY-023.md) · [Feature 03](../FEATURE.md)

Ship a self-contained 1 -> 2 -> 1 diamond example workflow (`examples/diamond/`) whose reviewer step deterministically and non-contradictorily exercises selective upstream retriggering on real agent runs, and declare the explicit `after` dependency in `examples/two-step/workflow.json`.

## Acceptance criteria

- Add `examples/diamond/` with root-relative paths (matching BUG-004 conventions):
  - `workflow.json` declaring parameter `topic`, protected globs `["checks/**", "prompts/**", "workflow.json"]`, and four steps:
    - `roster` (`after`: omitted/`[]`) writing `out/{topic}/roster.json`
    - `step_a` (`after: ["roster"]`) writing `out/{topic}/part_a.json`
    - `step_b` (`after: ["roster"]`) writing `out/{topic}/part_b.json`
    - `reviewer` (`after: ["step_a", "step_b"]`) writing `out/{topic}/review.json`
  - Plain, agent-agnostic step prompts under `examples/diamond/prompts/` (`roster.md`, `step_a.md`, `step_b.md`, `reviewer.md`) implementing a natural, non-contradictory cross-document review check:
    - `roster` defines the topic and two named aspects (`a` and `b`).
    - `step_a` writes `part_a.json` from `roster.json` only (passing `check_part.py` without needing `part_b.json`, which does not exist yet on pass 2; if a review finding supplies a `peer_tag`, `step_a` adds it to `part_a.json`).
    - `step_b` writes `part_b.json` from `roster.json` including a `peer_tag` slug derived from its output (passing `check_part.py`).
    - `reviewer` reads `part_a.json` and `part_b.json` and verifies that `part_a.json` carries a `peer_tag` matching `part_b.json`; when missing or mismatched, `reviewer` records a finding owned by `step_a` naming the exact `peer_tag` from `part_b.json` in `review.json` (never modifying `part_a.json` or writing `blocked.json`).
  - External Python check scripts under `examples/diamond/checks/` (`check_roster.py`, `check_part.py`, `check_review.py`) where `check_review.py` enforces clear ownership boundaries:
    - Invalid/missing `review.json` schema, invalid `owner` values inside `review.json`, or a false-negative `review.json` (claiming zero open findings when `part_a.json` is missing/mismatched on `peer_tag`) emits a finding owned by **`reviewer`** so `reviewer` retries and fixes its review.
    - Valid open findings recorded in `review.json` are emitted with their declared upstream `owner` (`step_a` or `step_b`) to trigger selective retriggering.
    - Exits `0` only when `part_a.json` matches `part_b.json`'s `peer_tag` and `review.json` records zero open findings.
- Update `examples/two-step/workflow.json` so `summary` declares `"after": ["spec"]`.
- Verify `tools/ralph --param topic=lantern --dry-run` works cleanly both inside `examples/diamond/` and when copied into a fresh git repository.

## Review case

Run `tools/ralph --dry-run` against both `examples/two-step/` and `examples/diamond/` (standalone and copied into a temp git repo) and confirm topological order, `after:` lines, and root-relative check commands render cleanly; confirm `check_review.py` emits a `reviewer`-owned finding when `review.json` claims zero findings despite a missing `peer_tag`, emits a `step_a`-owned finding when `review.json` records the mismatch, and exits `0` once `part_a.json` matches `part_b.json` with zero open findings.
