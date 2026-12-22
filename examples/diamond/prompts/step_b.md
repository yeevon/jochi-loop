# Specialist B

Read `out/{topic}/roster.json` and write `out/{topic}/part_b.json` as a UTF-8 JSON object covering aspect `b`:

- `schema_version`: integer `1`
- `topic`: exact string `"{topic}"`
- `aspect`: exact string `"b"`
- `title`: exact `aspects["b"]` string from `out/{topic}/roster.json`
- `summary`: a concise sentence of at least 12 characters describing aspect `b` of `{topic}`
- `peer_tag`: a required lowercase hyphenated slug string (at least 3 characters, matching `^[a-z0-9]+(?:-[a-z0-9]+)*$`) derived from aspect `b` (for example, `"{topic}-power-sync"`)
