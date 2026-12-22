# Roster

Create `out/{topic}/roster.json` as a UTF-8 JSON object defining two aspects (`a` and `b`) of `{topic}`:

- `schema_version`: integer `1`
- `topic`: exact string `"{topic}"`
- `aspects`: a JSON object with exact keys `"a"` and `"b"`, where each value is a concise title string of at least 4 characters (for example, `"optics"` and `"power-source"`)
