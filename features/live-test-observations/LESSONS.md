# Lessons Learned from Live Tests

What live tests taught us, how each problem was fixed, and the architectural decisions behind those fixes. The observations themselves are listed in the [index](README.md). This file keeps the reasoning, so a later change can see why things are the way they are.

Add an entry when a live test shows something new, when a fix approach is chosen or rejected, or when a decision changes the runner's contract. Never rewrite an entry once it is recorded: mark it Superseded and link to the entry that replaces it.

## Lessons

What the live tests showed about adopting jochi-loop, as opposed to individual defects.

### L-01 · Dry-run success does not mean the checks work

**Source:** [F-05](F-05.md) · 2026-12-22

The nine-step goblin-return-rpg workflow passed `--dry-run` cleanly on the first try, but a crashing check or a wrong owner would still have passed. The checks' behavior was found only by running each one by hand. The setup guide should not present a clean dry run as proof that a workflow is ready.

### L-02 · Wrapping an existing tool exposes rigid contracts

**Source:** [F-01](F-01.md), [F-04](F-04.md) · 2026-12-22

The trial's only glue code was a 64-line adapter. It existed to rename finding owners to step ids and to perform side effects that the check contract does not cover. When a target repo already has its own checks, the friction shows up where jochi-loop's contracts are stricter than the existing tools, not in workflow authoring itself.

### L-03 · Setup from the guide works; verbosity is the cost

**Source:** [F-06](F-06.md), [F-02](F-02.md), [F-03](F-03.md) · 2026-12-22

Setup took one pass with no dry-run iterations, and nothing in jochi-loop needed changing to reach a clean dry run. The remaining cost is repetition: shared write paths copied into every step, and one prompt file (or step-id inference) per small variation.

### L-04 · jochi sets the rule; authors do not configure it

**Source:** F-01 design review · 2026-12-22

When a contract needs a mapping or a convention, jochi defines one fixed rule and documents it. It does not add a configuration key and wait to see how authors use it. Every option an author must learn is adoption friction, and configurable mappings lead to tiebreak rules that are harder still to learn. Prefer a rule that works with zero configuration, plus the information a check needs in order to follow it.

## Fix approaches

One entry per observation that has been worked on: the options considered, the one chosen, and why the others were rejected.

### F-01 · Check owners must be step ids

**Status:** Fixed in 7a22f45 ([STORY-057](stories/STORY-057.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| A fixed owner rule set by jochi (D-03) | Chosen | Nothing to configure. Stage-style checks that report tool or skill names work unchanged, and upstream routing still works by naming a step id. |
| Owner aliases in `workflow.json` (`owns` per step), resolved to step ids | Rejected | Each workflow author has to design and keep a mapping. The trial's skill names (`coordinator`, `story-reviewer`) appear in every stage, so aliases also needed a tiebreak, which is another rule for authors to learn. Superseded D-01. |
| Treat every owner that is not a step id as the active step | Adopted in D-03, with limits | First rejected because a downstream check could not send work upstream. D-03 keeps step-id owners routed as before, so that objection no longer holds. Misspelling a step id still lands on the active step, which costs at most two passes before a `repeated` stop. |
| Keep the contract and ship an adapter template in `jochi-setup` | Rejected | No runner change, but every target repo keeps carrying an adapter. |

Revised 2026-12-22: the alias design was proposed, then dropped on the principle in L-04.

What remains for the trial: review checks still name `stage-N` explicitly, because jochi cannot know that a review's findings belong to the stage it reviews. They can read the valid step ids from `JOCHI_ANCESTORS` instead of hard-coding them. The adapter's receipt and baseline writes stay until D-02 is decided.

## Architectural decisions

Decisions that change or clarify the runner's contract. Each one records its context, the decision, and its consequences.

### D-01 · Aliases map to step ids; step ids stay the only internal owner

**Status:** Superseded by [D-03](#d-03--jochi-owns-the-owner-rule) · **Source:** F-01

**Context:** Checks that wrap existing tools report findings under their own domain names. The runner's routing, failure identity and state validation all assume that `owner` is a step id.

**Decision:** Aliases are an input-side translation only. After resolution, every stored finding is owned by a step id. An alias may not equal any step id.

**Open:** What happens when two steps list the same alias. Either reject it when the workflow loads (recommended: no ambiguity, a smaller change), or apply a tiebreak (the active step first, then the nearest ancestor).

**Consequences:** No changes to state-file format validation, retrigger logic, or `failure_id`. A finding gains an optional `reported_owner` field.

### D-02 · Check side effects remain undecided

**Status:** Open · **Source:** [F-04](F-04.md), [WATCH-011](../backlog/WATCH-011.md)

**Context:** The docs describe checks as read-only judges, but the trial's adapter writes a receipt and a baseline. How writes made by a check are attributed and committed is unspecified.

**Decision:** None yet. Wait for evidence from the first real run before choosing between documenting that checks may write and enforcing that they are read-only.

**Evidence (2026-12-22):** confirmed in run-001, which lost 3 passes. The cause is that the agent runs the check inside its session, so the check's writes count as the agent's writes ([F-04](F-04.md)).

### D-03 · jochi owns the owner rule

**Status:** Accepted · **Source:** F-01, L-04 · Supersedes D-01

**Context:** Checks that wrap existing tools report findings under the tools' own names, which are often shared across steps. The runner's routing, failure identity and state validation assume that `owner` is a step id.

**Decision:** Every finding is assigned to a step by one fixed rule:

1. An owner that is the active step or one of its ancestors is routed there, as before.
2. An owner that is any other step id (a sibling or a downstream step) halts the run with `check contract`, as before.
3. An owner that is not a step id, or no owner at all, belongs to the active step. A non-step-id name is kept on the finding as `label`, shown in the agent prompt, and included in failure identity.

Every check receives `JOCHI_STEP` (the active step id) and `JOCHI_ANCESTORS` (a JSON list of its ancestor step ids, in topological order) in its environment.

**Consequences:**
- `owner` is optional in check output, and an owner that is not a step id is no longer an error.
- Retriggering, tainted-pass filtering and state validation see only step ids and are unchanged.
- Failure identity is `(owner, label, check)` when a label is present. Findings without a label hash exactly as before, so saved states and existing failure ids stay valid.
- Misspelling a step id assigns the finding to the active step instead of halting. The cost is bounded by the `repeated` stop.
