# Cross-Specialist Reviewer

Read `out/{topic}/part_a.json` and `out/{topic}/part_b.json`, verify cross-document `peer_tag` alignment, and write `out/{topic}/review.json` as a UTF-8 JSON object:

- `schema_version`: integer `1`
- `approved`: boolean (`true` only when `findings` is empty; `false` when `findings` is non-empty)
- `findings`: list of open finding objects (`[]` when approved)

Review rules:

1. Check whether `out/{topic}/part_a.json` defines `"peer_tag"` equal to the exact `"peer_tag"` string in `out/{topic}/part_b.json`.
2. If `part_a.json` is missing `"peer_tag"` or its value differs from `part_b.json`'s `"peer_tag"`, set `"approved": false` and record one finding in `"findings"`:
   - `"owner"`: `"step_a"`
   - `"check"`: `"peer_tag"`
   - `"reason"`: a clear instruction naming the exact `"peer_tag"` string from `out/{topic}/part_b.json` that `step_a` must set in `out/{topic}/part_a.json`
3. When `review.json` records open upstream findings, running `python3 checks/check_review.py ...` will exit non-zero and output those `"step_a"`-owned findings — leave `review.json` saved with those findings and stop so the runner retriggers `step_a`. Never modify `part_a.json` or `part_b.json`, never omit an unfixed mismatch, and never write `blocked.json`.
4. When `part_a.json` carries the exact `"peer_tag"` from `part_b.json`, set `"approved": true` and `"findings": []` so `check_review.py` exits `0`.
