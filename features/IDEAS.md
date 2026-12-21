# Future Ideas

Possibilities noted during design that are intentionally excluded from the initial build. None is scheduled until the core features are proven on real runs.

## I-001 · Per-step model or tier routing

**Open · user suggestion**

Allow a workflow step to declare an abstract role or tier (for example `coder` vs `reviewer`, or `standard` vs `deep`) that maps to a specific model or effort level in configuration — for example, using Carbon for coder/producer steps and Neon for reviewer steps.

**Why deferred:** Initial setup keeps one uniform agent configuration across every step of a run so agent switching, resume behavior, and troubleshooting stay simple.

**Revisit when:** The four core features are proven end to end and real reviewer runs show value in pairing a lighter/faster producer model with a stronger reviewer model.
