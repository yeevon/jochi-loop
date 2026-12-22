# Feature 07 · Layered settings and agent defaults

**Proposed** · Depends on: [Feature 06](../06-quick-run/FEATURE.md) · [Feature index](../README.md)

As a user, I want to choose my default agent and common run options once, for my machine or for one repository, so a run needs no flags beyond the task, while anyone who needs full control can still configure everything.

## Context

The bundled `agents.json` defines several agents with one default. A user of a different agent passes `--agent` on every run, or copies a whole `agents.json`, because a repository's `agents.json` replaces the bundled file instead of adding to it. There is no per-user configuration, and nothing explains what to do when the default agent is not installed beyond an "executable not found" error.

## Scope

- **Settings layers**, each overriding the one before:
  1. built-in defaults;
  2. a per-user settings file under `$XDG_CONFIG_HOME/jochi-loop/` (default `~/.config/jochi-loop/`);
  3. a settings file in the target repository;
  4. command-line flags.
- **Settings covered:** default agent, `--limit`, `--timeout`, and `--max-workers`. Exact file names and format are settled in the first story; all files use the strict JSON loader.
- **Agents merge by name:** user and repository `agents.json` files add agents to, or override agents in, the bundled set instead of replacing it, so `{"default_agent": "NAME"}` alone is a complete configuration. Existing complete `agents.json` files keep working.
- **Clear first-run message:** when the selected agent's executable is not installed, the run stops with a message listing which configured agents are installed and the one line that sets a default. The runner never picks an agent on its own, because the wrong agent spends someone's quota and its name is recorded in the run.
- **Transparency:** `--dry-run` shows each effective setting and which layer it came from.
- **Resume:** settings resolved at start are recorded in state where they affect a run's behavior, and `--resume` keeps today's rules (a different `--agent` is allowed; conflicting workflow or params are refused).

## Out of scope

- Generating workflow files ([Feature 08](../08-init-scaffold/FEATURE.md)).
- Per-step model or tier routing ([I-001](../IDEAS.md#i-001--per-step-model-or-tier-routing)).
- Installers or putting `jochi-loop` on the user's `PATH`.

## Exit criteria

- Unit and stub tests cover precedence across all four layers, XDG resolution, agent merging (add, override, default only), the first-run message, `--dry-run` provenance, resume, and the commit audit on every run.
- Proven on a real run in which the agent is chosen only by a one-line settings file (no `--agent` flag), with a manual `git log` audit of the run branch.

## Stories

*To be broken down when this feature starts.*
