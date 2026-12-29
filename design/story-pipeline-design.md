# Story pipeline redesign

Outline for rebuilding the Goblin Return story tooling as three separate projects. Written 2026-12-21 after the Day 1 r13 run. Nothing here is built yet. The existing `goblin-return-rpg` repository stays as reference.

## Summary

- Three projects: a generic **Ralph loop**, a story **extractor**, and the **game**. A database comes later.
- Specialists read the raw daily source directly and cite line numbers. No shared extraction step sits between them and the text.
- Specialists run concurrently, each in its own agent, each writing to one predefined location.
- A reviewer validates every specialist output after they finish. A failed output retriggers only the specialist that wrote it.
- The loop and every skill file are agent agnostic. One agent does a whole run, chosen when the run starts: Codex, Claude Code, Gemini or another. A run that stops, for example when tokens run out, resumes on a different agent without redoing finished steps.
- The extractor is grown from one working specialist (character personality), proven on real output before the next one is added.

## The three projects

```mermaid
flowchart LR
    subgraph ralph[Ralph loop]
        runner[Runner]
        wf[Workflow file]
    end
    subgraph extractor[Extractor]
        src[Daily source files]
        spec[Specialists]
        rev[Reviewer]
        out[Approved documents]
    end
    subgraph game[Game]
        content[Day content]
        engine[Engine]
    end
    db[(Database, later)]

    wf --> runner
    runner -- runs steps of --> extractor
    src --> spec --> rev --> out
    out --> content --> engine
    out -.-> db
    db -.-> content
```

| Project | Owns | Knows nothing about |
| --- | --- | --- |
| Ralph loop | Running steps as fresh agent sessions, checking them, retrying, stopping, recording history | Stories, days, characters, the game |
| Extractor | Source files, specialist skills, output formats, checks, the reviewer, its own workflow file | How the loop is implemented, how the game renders content |
| Game | Engine, playable content, saves | How documents were extracted |
| Database (later) | Shared definitions and approved records across days | Not designed yet |

The only contract between Ralph and the extractor is the workflow file. The only contract between the extractor and the game is the format of the approved documents.

## Ralph loop

### What changes

The current runner is stable in its core loop. Three things tie it to this one story workflow, and each becomes configuration:

| Hard-coded today | Becomes |
| --- | --- |
| Imports the story stage checks | A check command per step, declared in the workflow file |
| Knows days, revisions and the review plan freeze | Named parameters passed on the command line and substituted into the workflow file |
| Fixed protected folders and prompt templates | Listed in the workflow file |
| Calls `codex exec` with Codex flags and profiles | An agent command declared in configuration |

### Workflow file

One file describes a workflow. This is a sketch of the shape, not a final format.

```json
{
  "parameters": ["day"],
  "protected": ["checks/**", "skills/**", "workflow.json"],
  "steps": [
    {
      "id": "roster",
      "prompt": "skills/roster/SKILL.md",
      "writes": ["out/day-{day}/roster.json"],
      "check": "python -m checks.roster out/day-{day}/roster.json"
    },
    {
      "id": "personality",
      "after": ["roster"],
      "prompt": "skills/personality/SKILL.md",
      "writes": ["out/day-{day}/personality.json"],
      "check": "python -m checks.personality out/day-{day}"
    }
  ]
}
```

- `after` declares dependencies. Steps whose dependencies have passed may run at the same time.
- `check` is any command. It exits zero on pass. On failure it prints findings as JSON, each with an owner step and a reason.
- A finding may name a different step as its owner. That is how a reviewer step retriggers one specialist.

### Agent agnostic

The runner never names a specific agent. It needs three things from one, and each is configuration:

| Need | How it is supplied |
| --- | --- |
| Start a fresh session with a prompt | A command template, with the prompt on standard input or in a file |
| Work in a given folder | A placeholder in the template |
| Return a final message | Standard output or an output file named in the template |

```json
{
  "agents": {
    "codex":  {"command": ["codex", "exec", "-C", "{workdir}", "-o", "{message_file}", "-"]},
    "claude": {"command": ["claude", "-p", "--output-format", "text"], "cwd": "{workdir}"},
    "gemini": {"command": ["gemini", "-p", "{prompt}"], "cwd": "{workdir}"}
  },
  "default_agent": "codex"
}
```

These commands are illustrations. Check each agent's current flags before relying on them.

- One agent runs every step of a run. It is chosen on the command line, for example `ralph run --agent gemini`, or falls back to the default. Steps never name an agent.
- Switching agent never resets work. Everything a run has achieved is on disk: the output files, the record of which steps passed, and the findings for the step in progress. `ralph resume --agent gemini` continues from the first unfinished step.
- Nothing an agent keeps privately is needed to continue: no session history, no memory, no agent-side cache. This is what makes the switch safe.
- The progress log records which agent ran each attempt.
- Model and effort settings belong to the agent entry, not to the runner.
- The runner judges a step only by the files it wrote and the check's result. It never reads the agent's own claim of success.

The same applies to the files agents read:

- Skill files are plain markdown instructions. They use no agent-specific features: no tool names, no slash commands, no vendor frontmatter beyond a name and description.
- Skills live in a neutral folder such as `skills/`, not `.agents/`, `.claude/` or `.codex/`. A thin pointer file per agent (`AGENTS.md`, `CLAUDE.md`) may link to them.
- A step prompt contains everything the session needs: the task, the input paths, the output path, the format and the check command. It assumes no memory and no agent-specific setup.
- Commands in prompts are ordinary shell commands that any agent can run.

### One step

```mermaid
flowchart TD
    start([Step is ready]) --> session[Start a fresh agent session<br/>with the step prompt and any findings]
    session --> paths{Edits outside<br/>its writable paths?}
    paths -- protected files --> halt([Stop the run:<br/>checks modified])
    paths -- other files --> revert[Revert them<br/>and record a finding]
    paths -- none --> check
    revert --> check[Run the step's check command]
    check --> ok{Findings?}
    ok -- none --> pass([Mark passed, commit,<br/>unlock dependent steps])
    ok -- yes --> same{Same failure<br/>as last attempt?}
    same -- yes --> stop([Stop: repeated failure])
    same -- no --> limit{Attempt limit<br/>reached?}
    limit -- yes --> stoplimit([Stop: limit])
    limit -- no --> session
```

### Concurrency

Several agents writing into one working tree at once breaks the current path enforcement, because the runner can no longer tell whose edit is whose. Two ways to handle it:

1. **One output location per step, shared tree.** Each step may only write its own declared paths, and those never overlap. Simple, but a stray edit can't be attributed to a step.
2. **One working copy per concurrent step.** Each agent works in its own copy. The runner takes only the declared output files back. Stray edits are attributable and never reach the main tree.

Option 2 is the safer default. Option 1 is acceptable for a first version if every step's check verifies its own file only.

## Extractor

### Source

- One day per file, plain text, with a checksum index. Line numbers are the citation unit.
- Specialists read the file for the requested day and nothing else from the story.
- A source file never changes once indexed. A corrected source is a new file version, and extractions made from the old one are stale.

### Flow for one day

```mermaid
flowchart TD
    src[/Day source file/] --> roster[Roster step<br/>names every person, place and thing once]
    roster --> fan{{Fan out}}
    fan --> p[Personality]
    fan --> r[Relationships]
    fan --> w[World rules]
    fan --> k[Knowledge]
    fan --> more[... added one at a time]
    p --> mech
    r --> mech
    w --> mech
    k --> mech
    more --> mech
    mech[Script checks per document<br/>format, real line numbers, roster names] --> bad1{Fails?}
    bad1 -- yes, one document --> retrig[Retrigger only<br/>that specialist]
    bad1 -- no --> review[Reviewer reads each document<br/>against its cited lines]
    review --> bad2{Findings?}
    bad2 -- yes, per document --> retrig
    retrig --> mech
    bad2 -- none --> done([Approved documents for the day])
```

### Why a roster step comes first

Personality and relationships both refer to the same people. If they run at the same time with no shared list, one writes "the editor" and the other writes "Mayumi", and nothing downstream can join them. The roster is deliberately small: stable names, aliases, and the lines where each first appears. It is the only thing specialists share.

### Specialist contract

Every specialist follows the same contract, so adding one is a copy of a working one.

| Item | Rule |
| --- | --- |
| Input | The day's source file and the roster |
| Output | Exactly one file at a predefined path, in a defined format |
| Citations | Every claim cites source line numbers |
| Names | Only names from the roster. A missing name is reported, not invented |
| Uncertainty | Stated in the document. Never resolved by guessing |
| Scope | Does not read or depend on another specialist's output |

### Retrigger sequence

```mermaid
sequenceDiagram
    participant R as Ralph runner
    participant P as Personality agent
    participant T as Relationships agent
    participant C as Script checks
    participant V as Reviewer agent

    R->>P: run (fresh session)
    R->>T: run (fresh session)
    P-->>R: personality.json
    T-->>R: relationships.json
    R->>C: check both documents
    C-->>R: pass
    R->>V: review all documents
    V-->>R: finding owned by personality
    R->>P: rerun with that finding only
    P-->>R: personality.json (revised)
    R->>C: check personality
    R->>V: review personality only
    V-->>R: no findings
    Note over R: Relationships was never rerun
```

### Reviewer

- Runs after the specialists, not between them, and never edits their documents.
- Reads each document against the lines it cites. Writes one findings file per document.
- Each finding names the document, the item, the cited lines and what is wrong.
- Script checks run first so the reviewer only spends effort on meaning: is the claim supported, is anything on those lines missing, is a one-off treated as a lasting trait.

### Build order

```mermaid
flowchart LR
    a[1. Source files<br/>one day each] --> b[2. Roster step<br/>on real Day 1]
    b --> c[3. Personality specialist<br/>on real Day 1]
    c --> d[4. Script checks<br/>for personality]
    d --> e[5. Reviewer<br/>for personality]
    e --> f[6. Retrigger loop<br/>proven end to end]
    f --> g[7. Second specialist,<br/>copied from the first]
    g --> h[8. Run both<br/>concurrently]
```

Each box is finished only when it has passed on real agent output for Day 1. Nothing later is started before that.

## Telemetry (future feature)

Not scheduled. Collect real-run evidence first, then decide what to build.

### Boundary

Jochi Loop produces events. It never consumes them and never depends on an observer. A telemetry failure must not interrupt a run, and the loop works the same with no observer present.

| Capability | Owner |
| --- | --- |
| Event generation, execution state, decision recording | Jochi Loop |
| Ingestion, storage, historical analysis, agent query tools | Existing tool, not a new project |
| Workflow recommendations | Host agent |

### Event contract

One JSON object per line (JSONL), standard library only, versioned. Each event carries: schema version, run ID, step ID, pass number, timestamp, event type and event data. This contract is the only integration point.

### Candidate tools

Not tested against Jochi Loop. Capabilities below come from vendor descriptions and need checking before any choice.

| Tool | Best for | Fit |
| --- | --- | --- |
| DuckDB | Local SQL over JSONL files, no ingestion service | Lowest adoption cost. Start here |
| Arize Phoenix | AI evaluation, OpenTelemetry traces, agent access | Needs trace instrumentation or an adapter. Evaluate later |
| Grafana + Loki | Operational logs and dashboards | Needs log ingestion. Evaluate if dashboards are wanted |
| OpenTelemetry Collector | Interoperability, parses JSON log files | Lets events reach other tools without an SDK inside the loop. Investigate |

### Basic integration plan

1. Define the event contract and emit events from the runner to a JSONL file under `.jochi/`.
2. During real-project testing, analyze the files with DuckDB SQL.
3. Only if the questions outgrow SQL, evaluate Phoenix, Loki or an OpenTelemetry Collector against the same files.
4. Build a separate observer only if no existing tool answers what the host agent needs.

This also gives the evaluation questions in [backlog WATCH-013 to WATCH-019](../features/backlog/README.md) the evidence they need.

## Design rules

1. **Prove each piece on a real run before building the next.** No check is written against invented test data.
2. **A check may only require what exists at that point.** Nothing may depend on names, IDs or files that a later step creates.
3. **Nobody agrees on names in advance.** The roster is the one shared list. Everything else is matched through source line numbers.
4. **One format per document, defined once.** The same definition validates the file and produces the instructions the agent sees.
5. **A check reports every problem at once**, each with the step that owns it.
6. **Start with the fewest checks that catch real failures.** Add one only when a real run shows it is needed.
7. **No backwards compatibility with the old archive.** Old revisions stay in the old repository.
8. **Agent agnostic.** The runner, workflow file, skills and prompts name no specific agent. Anything agent-specific lives in one configuration entry. A run can stop on one agent and resume on another without losing finished steps.

## Lessons learned

### What held up

| Practice | Evidence |
| --- | --- |
| One fresh agent session per step, with an outside runner deciding pass or retry | The original Ralph was a single agent turn told to loop. It stopped early in r10–r12. The external runner in r13 did not |
| Checks that list every failure with an owner | The old gate stopped at its first error and showed one issue for r12. The reworked gate showed 40 |
| Reverting edits outside the step, stopping when checks are edited | Worked as designed in r13 |
| Stopping when the same failure repeats | Stopped r13 twice instead of burning passes |
| Self-contained skill files with one valid and one rejected example | Replaced skills that each chained about ten documents |
| Required facts must appear as text the player reads | Scene membership alone had let facts pass without being shown |

### What failed, and why

| Failure | Cause | Rule that prevents it |
| --- | --- | --- |
| The full gate only ever passed on test data | The test plan was generated from the finished records, so plan and records always agreed | 1 |
| r13 could not pass stage 0 | The review plan had to contain record IDs, scene names and lineage that only exist after later stages | 2, 3 |
| Reviewer and producers could not match | Matching was by exact ID, and producers were forbidden from reading the reviewer's IDs | 3 |
| Codex invented its own plan layout | The plan format was one sentence of prose with no schema | 4 |
| Missing plan fields surfaced one crash at a time | The stage check verified four fields while the next step needed twelve | 5 |
| The runner rejected its own stage check's receipt | Runner tests used a stub agent that never ran the check | 1 |
| 25 roles, three coordinators, contradicting guides | Roles and rules were added per incident without removing the old ones | 6 |
| Harness grew far larger than the product | Checks, protocol and archive support were built before a single day was extracted end to end | 1, 6, 7 |
| The runner only works with Codex | It builds the `codex exec` command and checks Codex profile files in code. Skills sit in `.agents/` with Codex conventions | 8 |
| Day 1 answers leaked into general guidance | The rubric and guides were written against Day 1 line numbers | 4 |
| Copy-paste coverage reasons | The check accepted any non-empty reason | 6, caught by the reviewer |

### What to carry over from the old repository

- The runner's core loop, state file, progress log and path enforcement.
- The ten consolidated skill files, as raw material for specialist prompts.
- The daily source index with checksums.
- The idea of binding an approval to a git commit.

### What to leave behind

- The review plan written before production.
- Records shared in one file with per-role sections.
- The receipts protocol, the audit trail of per-output events, and both gates.
- The Day 1 rubric and the archived revisions r1–r13.

## Open questions

1. Does the roster cover only people, or also places and things from the start?
2. What is the document format: JSON checked by a schema, or markdown with a fixed structure?
3. Shared tree or one working copy per concurrent step for the first version?
4. Does the reviewer run at a different model or effort level from the specialists? It uses the same agent as the rest of the run.
5. Which documents does the game need first? That decides the order specialists are added after personality.
