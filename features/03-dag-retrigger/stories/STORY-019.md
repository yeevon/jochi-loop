# STORY-019 · Validate step `after` dependency graph and compute topological order

**Implemented** · Depends on: None · [Feature 03](../FEATURE.md)

Validate step-level `after` dependencies in `ralph/workflow.py` before pass 0 and compute a deterministic topological order plus ancestor/descendant lookup tables so the runner can schedule DAG steps and validate cross-step finding owners safely.

## Acceptance criteria

- Support optional `after` on each step in `workflow.json` (defaulting to `[]` when omitted).
- Treat `after` entries as literal step IDs (no `{param}` placeholder substitution).
- Validate `after` in `load_workflow()` and raise `Stop` before pass 0 on any error:
  - `after` must be a list of non-empty strings (reject non-lists such as `null` or strings, and reject blank/non-string items).
  - Reject duplicate step IDs within a single step's `after` list.
  - Reject unknown step IDs referenced in `after` (naming the step and unknown dependency).
  - Reject self-dependencies (`step_id in step['after']`) and dependency cycles of any length (2-node, multi-node, or disconnected cycles alongside valid roots), naming the involved step(s).
- Compute a canonical topological order using Kahn's algorithm breaking ties by `workflow.json` declaration order so:
  - Every dependency appears before every step that lists it in `after`.
  - Independent steps and legacy workflows without `after` preserve their declared order.
- Keep `steps` in declared order (with each step carrying its normalized `after: list[str]`) and expose deterministic graph metadata on both the loaded and resolved workflow dicts:
  - `order`: `list[str]` of step IDs in canonical topological order
  - `steps_by_id`: `dict[str, dict]` mapping `step_id` to its step object
  - `ancestors`: `dict[str, list[str]]` mapping each `step_id` to its transitive upstream dependencies in topological order
  - `descendants`: `dict[str, list[str]]` mapping each `step_id` to its transitive downstream dependents in topological order

## Review case

Unit tests in `tests/test_workflow.py` verify valid graphs (omitted `after`, linear, diamond, multi-root, out-of-order declarations), verify `Stop` is raised for non-list/blank/duplicate/unknown `after` entries and self/2-node/3-node/disconnected cycles, and assert deterministic `order`, `steps_by_id`, `ancestors`, and `descendants`.
