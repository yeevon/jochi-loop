# STORY-013 · Invoke configured agents via command templates

**Implemented** · Depends on: [STORY-012](STORY-012.md) · [Feature 02](../FEATURE.md)

Replace the hardcoded `codex exec` call in `Runner.invoke()` with generic command-template execution that supports stdin, inline prompt arguments, prompt files, stdout capture, and message output files.

## Acceptance criteria

- Render each element of the selected agent's `command` and `cwd` using `{workdir}` (resolved repository path), `{prompt}` (rendered prompt text), `{prompt_file}` (temporary UTF-8 file containing the prompt), and `{message_file}` (temporary file path for final message output).
- Deliver the prompt based on template placeholders:
  - If `{prompt}` or `{prompt_file}` is used in `command`, do not pipe the prompt on stdin (`stdin=subprocess.DEVNULL`).
  - Otherwise, pass the rendered prompt text on `stdin`.
- Capture the final message based on template placeholders:
  - If `{message_file}` is used in `command`, read the final message from that file when present and non-empty (falling back to stdout/stderr details if empty or missing).
  - Otherwise, capture subprocess `stdout` as the final message (falling back to `stderr` details if `stdout` is empty).
- Execute every pass in `cwd` (defaulting to `{workdir}`) as a completely fresh subprocess with no session ID, memory, or agent-private state passed between passes.
- Preserve timeout handling (`--timeout`) and clean up temporary prompt/message files after each pass.

## Review case

Stub tests execute four distinct configured agents—(1) stdin + `{message_file}`, (2) stdin + stdout, (3) `{prompt}` arg + stdout, and (4) `{prompt_file}` + stdout—verifying each receives the full prompt, runs in `{workdir}`, and records its final message under `.ralph/runs/<run_id>/pass-NN.md`.
