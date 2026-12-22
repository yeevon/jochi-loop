# Specialist A

Read `out/{topic}/roster.json` and write `out/{topic}/part_a.json` as a UTF-8 JSON object covering aspect `a`:

- `schema_version`: integer `1`
- `topic`: exact string `"{topic}"`
- `aspect`: exact string `"a"`
- `title`: exact `aspects["a"]` string from `out/{topic}/roster.json`
- `summary`: a concise sentence of at least 12 characters describing aspect `a` of `{topic}`
- `peer_tag` (optional on initial pass):
  - When `Previous findings` is `None.`, omit `peer_tag` (do not read `part_b.json` or invent a `peer_tag`).
  - When `Previous findings` specifies a `peer_tag` slug to match `part_b.json`, set `"peer_tag"` in `out/{topic}/part_a.json` to that exact slug string while keeping all other valid fields intact.
