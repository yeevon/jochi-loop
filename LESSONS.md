# Lessons Learned from Live Tests

What live tests taught us, how each problem was fixed, and the architectural decisions behind those fixes. The observations themselves are listed in the [index](features/live-test-observations/README.md). This file keeps the reasoning, so a later change can see why things are the way they are.

Add an entry when a live test shows something new, when a fix approach is chosen or rejected, or when a decision changes the runner's contract. Never rewrite an entry once it is recorded: mark it Superseded and link to the entry that replaces it.

## Lessons

What the live tests showed about adopting jochi-loop, as opposed to individual defects.

### L-01 · Dry-run success does not mean the checks work

**Source:** [F-05](features/live-test-observations/F-05.md) · 2026-12-22

The nine-step goblin-return-rpg workflow passed `--dry-run` cleanly on the first try, but a crashing check or a wrong owner would still have passed. The checks' behavior was found only by running each one by hand. The setup guide should not present a clean dry run as proof that a workflow is ready.

### L-02 · Wrapping an existing tool exposes rigid contracts

**Source:** [F-01](features/live-test-observations/F-01.md), [F-04](features/live-test-observations/F-04.md) · 2026-12-22

The trial's only glue code was a 64-line adapter. It existed to rename finding owners to step ids and to perform side effects that the check contract does not cover. When a target repo already has its own checks, the friction shows up where jochi-loop's contracts are stricter than the existing tools, not in workflow authoring itself.

### L-03 · Setup from the guide works; verbosity is the cost

**Source:** [F-06](features/live-test-observations/F-06.md), [F-02](features/live-test-observations/F-02.md), [F-03](features/live-test-observations/F-03.md) · 2026-12-22

Setup took one pass with no dry-run iterations, and nothing in jochi-loop needed changing to reach a clean dry run. The remaining cost is repetition: shared write paths copied into every step, and one prompt file (or step-id inference) per small variation.

### L-04 · jochi sets the rule; authors do not configure it

**Source:** F-01 design review · 2026-12-22

When a contract needs a mapping or a convention, jochi defines one fixed rule and documents it. It does not add a configuration key and wait to see how authors use it. Every option an author must learn is adoption friction, and configurable mappings lead to tiebreak rules that are harder still to learn. Prefer a rule that works with zero configuration, plus the information a check needs in order to follow it.

### L-05 · Anything the agent runs counts as the agent's edit

**Source:** [F-04](features/live-test-observations/F-04.md) · 2026-12-22

Path enforcement cannot tell who wrote a file during a session. Every command the prompt tells the agent to run (here the step's check) has its writes counted against the agent's `writes`. When jochi asks the agent to run something with side effects, jochi must also undo those side effects; it cannot rely on the command's author to know.

### L-06 · A strict, simple name rule beats guessing intent

**Source:** [F-12](features/live-test-observations/F-12.md), [F-13](features/live-test-observations/F-13.md) · 2026-12-22

Fuzzy matching (ignoring case, collapsing whitespace) tries to guess what a check meant, and every guess needs its own tiebreak. A rule an author can read in one line works better: trim the ends, reject whitespace inside, match exactly. Everything else about a name is the author's choice. This is L-04 applied to syntax.

### L-07 · Own the ways a run stops instead of defending against every way it can be killed

**Source:** [F-16](features/live-test-observations/F-16.md), [F-17](features/live-test-observations/F-17.md) · 2026-12-22

Handling every signal in every helper grows into hardening against deliberate misuse, which never ends. What matters is that jochi stops its own children completely and that the ways people really stop a program (Ctrl-C, closing the window, a stop command) end cleanly. Anything else is declared unsupported.

## Fix approaches

One entry per observation that has been worked on: the options considered, the one chosen, and why the others were rejected.

### F-01 · Check owners must be step ids

**Status:** Fixed in 7a22f45 ([STORY-057](features/live-test-observations/stories/STORY-057.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| A fixed owner rule set by jochi (D-03) | Chosen | Nothing to configure. Stage-style checks that report tool or skill names work unchanged, and upstream routing still works by naming a step id. |
| Owner aliases in `workflow.json` (`owns` per step), resolved to step ids | Rejected | Each workflow author has to design and keep a mapping. The trial's skill names (`coordinator`, `story-reviewer`) appear in every stage, so aliases also needed a tiebreak, which is another rule for authors to learn. Superseded D-01. |
| Treat every owner that is not a step id as the active step | Adopted in D-03, with limits | First rejected because a downstream check could not send work upstream. D-03 keeps step-id owners routed as before, so that objection no longer holds. Misspelling a step id still lands on the active step, which costs at most two passes before a `repeated` stop. |
| Keep the contract and ship an adapter template in `jochi-setup` | Rejected | No runner change, but every target repo keeps carrying an adapter. |

Revised 2026-12-22: the alias design was proposed, then dropped on the principle in L-04.

Live test (2026-12-22): confirmed on goblin with no-op and stand-in agents, including a forced stage 0 defect routed back upstream through `JOCHI_ANCESTORS` (details in [F-01](features/live-test-observations/F-01.md)). Follow-ups found: [F-12](features/live-test-observations/F-12.md) (a typo of a step id becomes a label), [F-13](features/live-test-observations/F-13.md) (labels are not sanitized), and [F-14](features/live-test-observations/F-14.md) (the `JOCHI_*` variables are missing when the agent runs the check).

Follow-ups fixed in [STORY-059](features/live-test-observations/stories/STORY-059.md) (decision D-05).

What remains for the trial: review checks still name `stage-N` explicitly, because jochi cannot know that a review's findings belong to the stage it reviews. They can read the valid step ids from `JOCHI_ANCESTORS` instead of hard-coding them. The adapter's receipt and baseline writes stay until D-02 is decided.

### F-04 · Checks run inside the agent session, so their writes fail the pass

**Status:** Fixed in c66aba7 ([STORY-058](features/live-test-observations/stories/STORY-058.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Agents run the check through a jochi wrapper that undoes the check's writes; the runner's check run keeps its writes (D-04) | Chosen | Nothing for check authors to learn or configure, and existing checks with side effects work unchanged. |
| A `workflow.json` key listing paths a check may write | Rejected | Configuration every author has to get right (L-04), and it would still let an agent's check run change those paths. |
| An environment variable set only for the runner's check run, so a check skips side effects otherwise | Rejected | Every check author has to know and follow the convention. `JOCHI_STEP` already exists for F-01, but relying on it puts the burden back on the author. |
| Stop telling the agent to run the check | Rejected | The agent loses its self-check, so more passes would fail. |

Remaining risk: an agent that ignores the prompt and runs the bare check command hits F-04 again.

Live test (2026-12-22): confirmed on goblin with a stand-in agent and a real Codex run (stage 0 and stage 1 each passed on their first pass, no `paths` findings). A bare check still fails as before. Follow-ups found: [F-15](features/live-test-observations/F-15.md) (tracked non-ASCII names are deleted instead of restored, a defect in `revert_paths` that predates F-04), [F-16](features/live-test-observations/F-16.md) (a killed check leaves its writes), and [F-17](features/live-test-observations/F-17.md) (`--timeout` does not bound `--run-check`). A check that runs `git add` also leaves the file staged.

### F-12, F-13 · Owner names: typos become labels; labels are not sanitized

**Status:** Fixed in 64ca1af ([STORY-059](features/live-test-observations/stories/STORY-059.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Trim the ends of an owner, halt on whitespace inside it, match case-sensitively (D-05) | Chosen | One rule, nothing to configure. Padding (`"a "`) reaches the right step, and a label can no longer hold a newline, so it cannot forge prompt lines. |
| Halt when a label matches a step id ignoring case and whitespace | Rejected | Guesses intent; step ids that differ only by case would make it ambiguous (L-06). |
| Silently correct a near match to the step id | Rejected | Same guess, and a wrong guess retriggers the wrong step without telling anyone. |
| Collapse whitespace and cap label length | Rejected | Rewrites what the check said. Rejecting inner whitespace removes the forging problem; length is the author's choice. |

Remaining risk: a case mismatch (`Stage-0` for `stage-0`) is still a label on the active step, by design. The `repeated` stop bounds the cost, and the setup guide's troubleshooting table names the symptom.

### F-14 · The step variables were missing when the agent ran the check

**Status:** Fixed in 64ca1af ([STORY-059](features/live-test-observations/stories/STORY-059.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Set `JOCHI_STEP` and `JOCHI_ANCESTORS` for the agent session too | Chosen | The wrapped check inherits them, so both runs of a check see the same values. Nothing for authors to handle. |
| Document that checks must tolerate the variables' absence | Rejected | A convention every author must know (L-04). |

### F-15 · Restoring deletes tracked files whose names git quotes

**Status:** Fixed in a10da59

| Option | Verdict | Reason |
| --- | --- | --- |
| Read `ls-tree` and `ls-files` with `-z` | Chosen | Two lines; matches how `changed_paths` already reads git output. Covers non-ASCII names and names with quotes, backslashes or control characters. |
| Refuse to run on a dirty tree | Rejected | The runner already does. The bug happens mid-pass, when the tree is dirty by design. |
| Ask target repos to avoid unusual file names, or set `core.quotepath=false` | Rejected | A rule for authors (L-04), and `core.quotepath=false` still quotes names with quotes, backslashes or control characters. |

### F-23, F-24, F-25 · Gaps from testing vars, and an opaque repeated stop

**Status:** Fixed in f14419e

| Issue | Fix | Reason |
| --- | --- | --- |
| F-23: a var value's placeholders were never filled in | Fill them in from parameters and computed parameters | A per-step path built from a parameter is the common case; the agent was guessing the value. |
| F-24: a misspelled prompt placeholder passed silently | Warn in `--dry-run`; do not refuse | Prompt files may contain braces, so refusing would break valid prompts. |
| F-25: a `repeated` stop gave only a hash | Name the reporter, the owner, the findings, and a fix that changed no files | A producer and a reviewer disagreeing needs a person; the stop should say so without digging through files and commits. |

### F-02, F-03 · Derived parameters and per-step values

**Status:** Fixed in 74041ea

| Issue | Option | Verdict | Reason |
| --- | --- | --- | --- |
| F-02 | `computed`: a shell command per parameter, run once at start, value saved for resume | Chosen | The target repository owns the lookup; the runner only fixes when it runs, what output is valid, and that a resume does not drift. |
| F-02 | A command step that writes the value to a file | Rejected | Paths in `writes` and `check` cannot read a file, and every prompt would have to repeat the lookup. |
| F-03 | Per-step `vars`, substituted like parameters | Chosen | One shared prompt file stays one file; the value is explicit in `workflow.json`, not inferred by the agent from the step id. |
| F-03 | A prompt file per step | Rejected | Copies that differ by one number drift apart. |

### F-05, F-06 · Checks untested before a run; shared write paths repeated

**Status:** Fixed in 0703b24

| Issue | Option | Verdict | Reason |
| --- | --- | --- | --- |
| F-05 | `--dry-run --run-checks`: run each check once with its writes undone, report crashes, timeouts and bad owners | Chosen | Reuses `--run-check`'s undo and the runner's own owner rule, so the dry run finds what a real run would halt on, before any agent quota is spent. |
| F-05 | Run checks in every dry run | Rejected | Checks can be slow or write files; a plain dry run stays instant and side-effect free. |
| F-06 | Named `write_groups` referenced as `@name` | Chosen | The real workflow shares paths between some steps only; groups remove the repetition without widening any step's writes. |
| F-06 | A `common_writes` added to every step | Rejected | Would have let the trial's review steps write stage files. |

### F-20, F-21, F-22 · Small gaps from the command-step tests and an agent switch

**Status:** Fixed in 41a2437

| Issue | Fix | Reason |
| --- | --- | --- |
| F-20: only command steps still needed an agent | Check the agent's executable only when a step is an agent step | Matches what the README promised; correcting the wording instead would leave a needless requirement. |
| F-21: `step complete` after a stop before any pass | Print `step none` | No step was complete; the tree and state were already right. |
| F-22: no `agy`, broken `gemini` | Add `agy` with the command the trial proved; remove `gemini` | A bundled entry that refuses to work misleads more than a missing one; repositories can still define it. |

### F-19 · The undo in `--run-check` fails when `.git` is read-only

**Status:** Fixed in 5938e83

| Option | Verdict | Reason |
| --- | --- | --- |
| Write HEAD's content into the working tree; use the index only to unstage what the check staged; no optional locks | Chosen | Needs no write to `.git`, keeps checkout's filters and modes, and works in any sandbox that lets the agent edit its files. |
| Tell users to give agents write access to `.git` | Rejected | A rule for authors (L-04), and the sandbox may not allow it. |
| Leave the undo to the runner after the pass | Rejected | The agent would see the check's writes and could fail its pass on them, which is what F-04 fixed. |

### F-16, F-17 · A killed check leaves its writes; `--timeout` does not bound `--run-check`

**Status:** Fixed in 9e9b099 ([STORY-060](features/live-test-observations/stories/STORY-060.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| jochi owns stopping: process-group kills, plus Ctrl-C, a closed terminal and `--stop` cancelling the running pass (D-06) | Chosen | Fixes the real cause (the runner killed only the agent, leaving its children writing) and gives users clean, documented ways to stop. |
| Handle SIGTERM and SIGINT in `--run-check` so it restores before exiting | Rejected | Defends one helper against one kind of kill; the agent's other children still outlive it. |
| Give `--run-check` its own timeout through an environment variable | Rejected | An equal limit expires with the pass anyway; a shorter one needs a new setting (L-04). The process group already bounds it. |
| Let a stopped pass finish first | Rejected | A closed terminal cannot wait up to `--timeout`; one behavior for all three ways keeps the rule simple. |

Remaining risk: `kill`, SIGTERM or SIGKILL sent to the runner can still leave uncommitted files; this is documented as unsupported, with the cleanup steps.

Retest (2026-12-22): the runner's check and agent sessions are bounded and killed whole, but `--run-check` itself still had no timeout, so a hung check could hold a pass for up to the session timeout (an hour by default). The rejection of a separate `--run-check` timeout above is superseded by D-07; see the next entry.

### F-17 gap · `--run-check` has no timeout of its own

**Status:** Fixed in 2aef6da ([STORY-061](features/live-test-observations/stories/STORY-061.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| A separate `--check-timeout` (default 600) for every check run, passed to the agent session; `--timeout` bounds only sessions (D-07) | Chosen | The only option that stops a hung check from holding the pass; the user picks the value. |
| `--run-check` uses the same `--timeout` | Rejected | With the default of 3600 a hung check still holds the agent for an hour. |
| Put the inner check in the agent's process group and kill only its shell on timeout | Rejected | The check's children keep running inside the session until it ends. |

`--run-check` gives the check its own process group so it can kill it on timeout. That group would escape the runner's kill of the agent's group, so `--run-check` records it in a folder the runner names (`JOCHI_GROUPS`), and the runner kills every recorded group when the session ends.

### F-10 · Review sessions use up the pass limit

**Status:** Fixed in 6eb6851 ([STORY-062](features/live-test-observations/stories/STORY-062.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Count passes per step; the loop is the highest step count, and `--limit` caps each step (D-08) | Chosen | Small change, no domain knowledge: a review's count rises with the step it reviews, so it never raises the loop alone. |
| A review phase inside a step, as in Ralph | Deferred | Matches Ralph exactly and removes review steps, but changes the workflow model; worth revisiting if F-03 still hurts. |
| Do not count review steps | Rejected | jochi cannot tell which steps are reviews without a domain concept or author configuration. |
| Documentation only | Rejected as the fix | Clarifies the cost but leaves the limit meaning "sessions", not "attempts". |

Trade-off accepted by the owner: a loop that never settles can cost up to about N × steps sessions instead of N, which makes F-09 more important.

### F-18 · The runner leaves the repository on the run branch

**Status:** Fixed in 2a35f07 ([STORY-063](features/live-test-observations/stories/STORY-063.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Stay on the run branch, print how to return, and refuse a new run on a `jochi/` branch (D-09) | Chosen | Keeps `--resume` and inspection working and closes both ways the trial went wrong. |
| Switch back to the start branch when a run ends | Rejected | The run's state is committed only on the run branch, so `--resume` would find no run, and the result could not be inspected in place. |
| Only print the branch to return to | Rejected alone | Helps, but a new run started on the run branch would still build on it silently. |

### F-09 · Repeat detection only compares consecutive failures

**Status:** Fixed in c7e7806 ([STORY-064](features/live-test-observations/stories/STORY-064.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Count each step's failure ids since it last passed; 3 of one id is a repeat (D-10) | Chosen | Catches cycles with a small change; a step that keeps passing between failures is making progress and is not stopped. |
| Any recurrence (2) | Rejected | Failure ids name checks, not problems, so run-004's improving reviews (`3c27` twice) would have stopped. |
| A `--repeat N` flag | Rejected for now | jochi sets the rule; the per-step limit is already the user's knob for cost. |
| Cap retriggers per step | Superseded | The per-step limit from D-08 already caps them. |

### F-11 · An agent cannot send work upstream

**Status:** Fixed in 3feb86b ([STORY-065](features/live-test-observations/stories/STORY-065.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| A root `upstream.json` that the runner turns into an `upstream` finding owned by an ancestor (D-11) | Chosen | Reuses the retrigger path, the owner rule and the repeat memory; nothing new for target repos to configure. |
| Identify each report by its reason text | Rejected | Agents reword every session, so repeat detection would almost never fire and only the limit would end a disagreement. |
| Leave it to checks (an adapter that reads the agent's notes) | Rejected | Each target would need its own rule, as the trial's adapter did for one defect. |

### F-07 and F-08 · No run-start hook; no step without an agent

**Status:** Fixed in c2af204 ([STORY-066](features/live-test-observations/stories/STORY-066.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| A command step (`run` instead of `prompt`) that runs like a check and is a normal step otherwise (D-12) | Chosen | One feature covers both: as the first step it is the run-start hook, between stages it replaces check side effects. Retriggers, limits, repeat rules and commits need nothing new. |
| A top-level `setup` command run once per run | Rejected | Covers F-07 only, and needs its own rules for resume, failure and commits. |
| Keep doing it inside checks | Rejected | Mixes judging with doing, and it is what forced the trial's adapter. |

### F-26 · A rerun step is not told what was decided in earlier passes

**Status:** Fixed, not yet committed ([STORY-067](features/live-test-observations/stories/STORY-067.md))

| Option | Verdict | Reason |
| --- | --- | --- |
| Keep each pass's findings in the state and list the relevant ones in the prompt, with the paths of the full record (D-13) | Chosen | Works in every workflow with no configuration, and gives the reason for a decision where it is needed. |
| Only point the prompt at `.jochi/` | Rejected | The logs held a failure hash and the agent's own summary, not the findings. |
| Stop or warn when a file returns to an earlier version | Not now | Treats the symptom; add it if rounds still undo each other knowingly. |

## Architectural decisions

Decisions that change or clarify the runner's contract. Each one records the issues it applies to, its context, the decision, and its consequences.

| Decision | Issues | Status |
| --- | --- | --- |
| [D-01](#d-01--aliases-map-to-step-ids-step-ids-stay-the-only-internal-owner) · Aliases map to step ids | F-01 | Superseded by D-03 |
| [D-02](#d-02--check-side-effects-remain-undecided) · Check side effects remain undecided | F-04 | Superseded by D-04 |
| [D-03](#d-03--jochi-owns-the-owner-rule) · jochi owns the owner rule | F-01 | Accepted |
| [D-04](#d-04--checks-may-write-only-the-runners-check-run-counts) · Checks may write; only the runner's check run counts | F-04 | Accepted |
| [D-05](#d-05--owner-names-are-trimmed-exact-and-have-no-inner-whitespace) · Owner names are trimmed, exact, and have no inner whitespace | F-12, F-13, F-14 | Accepted |
| [D-06](#d-06--jochi-owns-stopping-ctrl-c-a-closed-terminal-or---stop) · jochi owns stopping: Ctrl-C, a closed terminal, or `--stop` | F-16, F-17 | Accepted |
| [D-07](#d-07--checks-have-their-own-timeout) · Checks have their own timeout | F-17 | Accepted |
| [D-08](#d-08--the-pass-limit-is-per-step-the-loop-is-the-highest-step-count) · The pass limit is per step; the loop is the highest step count | F-10 | Accepted |
| [D-09](#d-09--a-run-ends-on-its-branch-and-says-how-to-get-back) · A run ends on its branch and says how to get back | F-18 | Accepted |
| [D-10](#d-10--a-failure-that-returns-3-times-since-the-step-last-passed-is-a-repeat) · A failure that returns 3 times since the step last passed is a repeat | F-09 | Accepted |
| [D-11](#d-11--agents-send-work-back-with-upstreamjson) · Agents send work back with upstream.json | F-11 | Accepted |
| [D-12](#d-12--command-steps-run-a-command-instead-of-an-agent) · Command steps run a command instead of an agent | F-07, F-08 | Accepted |
| [D-13](#d-13--a-rerun-step-is-told-what-earlier-passes-decided) · A rerun step is told what earlier passes decided | F-26 | Accepted |

### D-01 · Aliases map to step ids; step ids stay the only internal owner

**Status:** Superseded by [D-03](#d-03--jochi-owns-the-owner-rule) · **Issues:** [F-01](features/live-test-observations/F-01.md)

**Context:** Checks that wrap existing tools report findings under their own domain names. The runner's routing, failure identity and state validation all assume that `owner` is a step id.

**Decision:** Aliases are an input-side translation only. After resolution, every stored finding is owned by a step id. An alias may not equal any step id.

**Open:** What happens when two steps list the same alias. Either reject it when the workflow loads (recommended: no ambiguity, a smaller change), or apply a tiebreak (the active step first, then the nearest ancestor).

**Consequences:** No changes to state-file format validation, retrigger logic, or `failure_id`. A finding gains an optional `reported_owner` field.

### D-02 · Check side effects remain undecided

**Status:** Superseded by [D-04](#d-04--checks-may-write-only-the-runners-check-run-counts) · **Issues:** [F-04](features/live-test-observations/F-04.md) · Related: [WATCH-011](features/backlog/WATCH-011.md)

**Context:** The docs describe checks as read-only judges, but the trial's adapter writes a receipt and a baseline. How writes made by a check are attributed and committed is unspecified.

**Decision:** None yet. Wait for evidence from the first real run before choosing between documenting that checks may write and enforcing that they are read-only.

**Evidence (2026-12-22):** confirmed in run-001, which lost 3 passes. The cause is that the agent runs the check inside its session, so the check's writes count as the agent's writes ([F-04](features/live-test-observations/F-04.md)).

### D-03 · jochi owns the owner rule

**Status:** Accepted · **Issues:** [F-01](features/live-test-observations/F-01.md) · Supersedes D-01 · Based on L-04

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

### D-04 · Checks may write; only the runner's check run counts

**Status:** Accepted · **Issues:** [F-04](features/live-test-observations/F-04.md) · Supersedes D-02 · Based on L-04

**Context:** The agent is told to run the step's check, so a check's writes made during the agent session count as the agent's edits and fail the pass when they fall outside `writes` (F-04, 3 passes lost in run-001). Writes from the runner's own check run are already committed with the pass by `git add -A`, but nothing documents or decides that.

**Decision:**
- Checks may write. The runner's check run is the authoritative one, and its writes are committed with the pass.
- An agent runs the check through a jochi wrapper (`tools/jochi-loop --run-check -- <command>`). The wrapper runs the check, passes through its output and exit code, then restores every non-ignored file the check created, changed or deleted, so an agent's check run leaves no trace.
- The prompt and `jochi-pass` show only the wrapped command. Check authors need no convention or environment variable.

**Consequences:**
- Checks that write receipts or baselines work unchanged.
- An agent that runs the bare check command instead of the wrapper hits F-04 again, at today's cost.
- Not decided here (still WATCH-011): the runner's check run can write to protected paths without being stopped.

### D-05 · Owner names are trimmed, exact, and have no inner whitespace

**Status:** Accepted · **Issues:** [F-12](features/live-test-observations/F-12.md), [F-13](features/live-test-observations/F-13.md), [F-14](features/live-test-observations/F-14.md) · Extends D-03 · Based on L-04, L-06

**Context:** D-03 assigns any owner that is not exactly a step id to the active step. Testing it showed that padding or case differences in a step id silently land on the active step (F-12), that a label with a newline forges lines in the next prompt (F-13), and that `JOCHI_STEP` and `JOCHI_ANCESTORS` were missing when the agent ran the check (F-14).

**Decision:**
- Leading and trailing whitespace is trimmed from an owner before D-03's rule applies.
- An owner with whitespace inside it halts the run with `check contract`.
- Names are case-sensitive and otherwise unrestricted: `test_a`, `test_A`, `test-a` and `test-A` are four different names.
- This applies to labels too, so a label is a single token: a tool name with spaces (`source coverage`) must be joined (`source-coverage`). Applying the rule only to owners that look like step ids was considered and rejected: step ids cannot contain whitespace, so such a rule would never fire, and labels could again hold newlines that forge prompt lines (F-13).
- Step ids in `workflow.json` must not contain whitespace.
- The agent session gets the same `JOCHI_STEP` and `JOCHI_ANCESTORS` as the runner's check run.

**Consequences:**
- A stored label never contains whitespace; state validation enforces it.
- A label that was padded before now hashes without the padding, so its failure id changes once. Unpadded labels and unlabeled findings keep their ids.
- The `check contract` message lists the allowed step ids and the whitespace rule.
- A case mismatch still becomes a label, by design.

### D-06 · jochi owns stopping: Ctrl-C, a closed terminal, or `--stop`

**Status:** Accepted · **Issues:** [F-16](features/live-test-observations/F-16.md), [F-17](features/live-test-observations/F-17.md) · Based on L-04, L-07

**Context:** Testing F-04 showed that a killed `--run-check` leaves its writes and that `--timeout` does not reach it. The underlying cause was the runner itself: on a pass timeout it killed only the agent process, so anything the agent had started kept running while the runner checked and committed. A closed terminal or Ctrl-C left the same mess plus an uncommitted tree.

**Decision:**
- Agent sessions and checks run in their own process group, and the runner kills the whole group when the command exits, times out, or the run is stopped.
- A run stops in exactly three supported ways: Ctrl-C, closing its terminal, or `tools/jochi-loop --stop`. Each cancels the running pass: the tree goes back to the last recorded pass, the pass is not counted or committed, and `--resume` reruns the step.
- Any other way of killing the runner is unsupported and documented as such. jochi does not handle other signals.

**Consequences:**
- New stop reason `stopped` (exit 1), never saved: the saved state stays at the last recorded pass.
- The commit audit still holds (one commit per counted pass).
- Timeouts keep their behavior apart from the group kill.
- `--run-check` needs no signal handling and no timeout of its own.
- Process groups need a POSIX system, which jochi already assumes.

### D-07 · Checks have their own timeout

**Status:** Accepted · **Issues:** [F-17](features/live-test-observations/F-17.md) · Supersedes the timeout part of D-06 ("`--run-check` needs no ... timeout of its own")

**Context:** After D-06, a hung check that the agent ran through `--run-check` was still bounded only by the agent session timeout, an hour by default, and the agent could not tell a slow check from a stuck one. `--timeout` bounded both sessions and the runner's check run.

**Decision:**
- `--check-timeout SECONDS` (default 600) bounds every check run, the runner's and the agent's; `--timeout` bounds only agent sessions. Users choose both values.
- The runner passes the check timeout to the agent session (`JOCHI_CHECK_TIMEOUT`); `--run-check` enforces it, kills the check's whole group, restores its writes, and reports the same `timeout` finding as the runner.
- Check groups started by `--run-check` are recorded for the session (`JOCHI_GROUPS`) and killed when the session ends.

**Consequences:**
- A check that runs longer than 10 minutes now times out unless `--check-timeout` is raised.
- `--run-check` run by hand outside a session uses `--check-timeout` or the default.

### D-08 · The pass limit is per step; the loop is the highest step count

**Status:** Accepted · **Issues:** [F-10](features/live-test-observations/F-10.md) · Based on L-04

**Context:** A review is its own step, so each round of a stage and its review cost two passes against a run-wide limit of 20 that came from Ralph's single-threaded loop, where the review runs inside the stage's pass.

**Decision:**
- `--limit N` caps each step's passes. The run's loop is the most passes any one step has had.
- No step is marked as a review: in a review loop both steps advance together, so the highest count is the number of rounds.
- Defaults stay `--limit 20` and `--max-workers 1`. The docs suggest a lower limit with concurrency (for example 6 with 3 workers); users choose.

**Consequences:**
- Total sessions are bounded by about N × steps rather than N; reports show both the loop and the total.
- Concurrent batches are bounded only by `--max-workers`.
- Saved states need no migration: per-step counts come from each step's `attempt_history`.

### D-09 · A run ends on its branch and says how to get back

**Status:** Accepted · **Issues:** [F-18](features/live-test-observations/F-18.md)

**Context:** After run-004 ended, two commits landed on `jochi/run-004` and run-005 started from it, inheriting its files. The run branch is where state lives, so leaving it automatically would break `--resume`.

**Decision:**
- A run records where it started (`start_ref`) and, when it ends on its branch, prints the command to switch back.
- The `jochi/` branch namespace belongs to the runner: a new run refuses to start on one.
- `--resume` runs where the state is (the run branch); from any other branch it names the run branches that can be resumed.

**Consequences:**
- A branch made from a run branch under another name is not caught; the hint covers that case.
- Runs saved before D-09 have no `start_ref`; they still resume, and print no hint when the start is unknown.

### D-10 · A failure that returns 3 times since the step last passed is a repeat

**Status:** Accepted · **Issues:** [F-09](features/live-test-observations/F-09.md) · Related: [WATCH-004](features/backlog/WATCH-004.md)

**Context:** In run-003 a review cycled through three failure ids until the pass limit, and the back-to-back rule never fired. Reviewers are reset on every retrigger round, so their back-to-back memory never builds up.

**Decision:**
- Each step counts its failure ids since it last passed. The third occurrence of one id stops the run as `repeated <id>`.
- Retriggers do not reset the count; the step's own clean pass and a resume after a `repeated` stop do.
- The limit is fixed at 3, with no flag.

**Consequences:**
- A reviewer that finds new problems under the same check names stops after 3 rounds; item-level identity (WATCH-004) is the fix if real runs show that.
- With D-08, a non-converging loop is stopped by whichever comes first: the repeat or the per-step limit.

### D-11 · Agents send work back with upstream.json

**Status:** Accepted · **Issues:** [F-11](features/live-test-observations/F-11.md) · Based on D-03 and D-05

**Context:** Only a check could name an earlier step as the owner of a finding. In run-002 and run-005 the agent saw the upstream defect but could only report it or stop the run with `blocked.json`.

**Decision:**
- An agent writes `upstream.json` naming one ancestor, a reason and evidence. The runner consumes it and records a finding owned by that ancestor with the fixed check name `upstream`, skipping the step's check for that pass.
- Only ancestors are accepted, with the exact-name rules of D-05; anything else fails the reporting step.
- The fixed check name gives every report to one ancestor the same failure id, so a second report in a row stops as `repeated`.

**Consequences:**
- An agent can trigger reruns of earlier steps; the repeat rules (D-10) and the per-step limit (D-08) bound what that costs.
- The report is never committed; its content lives in the earlier step's findings, the pass message, and the progress log.

### D-12 · Command steps run a command instead of an agent

**Status:** Accepted · **Issues:** [F-07](features/live-test-observations/F-07.md), [F-08](features/live-test-observations/F-08.md) · Related: D-04

**Context:** Every step started an agent session. Work that needs no agent, such as preparing a folder before stage 0 or sealing a baseline between stages, had to run as a side effect of a check, which is why the trial needed an adapter and why the first real pass was lost (F-07).

**Decision:**
- A step has either `prompt` or `run`. A `run` command executes the way a check does and is judged by its exit code and the findings contract; its `check` is optional.
- Everything else is the same as for an agent step: `writes`, protected paths, one commit per pass, retriggers, the per-step limit, and the repeat rules.

**Consequences:**
- A run-start hook is simply a first command step; no separate setup phase exists.
- A command that fails on its own is retried once before the run stops as `repeated`, since nothing changes between identical runs; a flaky command gets one more chance.
- Checks can go back to only judging; D-04 still lets them write for the cases that need it.

### D-13 · A rerun step is told what earlier passes decided

**Status:** Accepted · **Issues:** [F-26](features/live-test-observations/F-26.md) · Based on L-04

**Context:** A fresh session per pass keeps an agent from trusting its own earlier claims, but it also hid the reasons for earlier decisions. In a real run a reviewer asked for a change, the next reviewer asked for the opposite, and the third passed the original file.

**Decision:**
- Each pass's findings are kept in its `attempt_history` entry. The prompt lists those the step reported or was sent, oldest first, and says where the full record is.
- Earlier decisions are settled, even debatable ones: they are evaluated after the run, not reargued during it. The agent may reverse one only if it made something fail or contradicts the step instructions or their sources, and must say which; preference is not a reason. It judges everything else afresh. The runner does not enforce this; the check stays the only judge.
- The author's prompt wins. If it says to disregard earlier passes, the runner neither overrides nor reports it.

**Consequences:**
- A reviewer now sees its predecessors' findings, which costs some independence. A run may finish with a debatable choice in place; that is intended, since rounds spent rearguing it cost tokens without moving the work forward.
- Prompts grow with each failed round. Reasons are cut at 600 characters, and the per-step limit bounds the number of rounds.
