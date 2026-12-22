# WATCH-012 · Agent-generated commits

**Watching** · Origin: external review finding (to be triaged) · Related: [WATCH-005](WATCH-005.md) · [Backlog index](README.md)

## What to watch for

Agents routinely perform Git operations during coding tasks, so commits during a pass are expected, not malicious. The existing commit audit mitigates this, so a runtime fix is not necessarily urgent.

## Condition to address

Only act if a real run shows the commit audit missing an agent commit, or agent commits breaking path enforcement (see WATCH-005).

## Potential fix (if triggered)

Not defined. Prefer extending the existing commit audit over adding runtime blocking.
