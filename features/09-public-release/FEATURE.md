# Feature 09 · Public release and portfolio readiness

**In progress** · Depends on: [Feature 05](../05-rename-and-docs/FEATURE.md) and the [live-test fixes](../live-test-observations/README.md); independent of Features 06 to 08, so it may be done before them · [Feature index](../README.md)

As the owner, I want the GitHub repository ready to make public, so a reviewer who has never heard of the project understands in a minute what it does and why, can see it run without an agent CLI or quota, and finds evidence of the engineering behind it.

## Context

The README is an accurate reference manual but a weak front page: the first screen is contract detail, not the problem being solved. A first run needs an agent CLI and spends quota. There is no license, no CI, and no stated platform support. Some tracked files carry private material from the trial on the owner's own target repository. The commit author email stays as it is (owner's decision).

## Scope

- **Repository hygiene (decisions first):**
  - Add a `LICENSE` file. *Decided: MIT.*
  - Remove the friction log's Google Doc ID from `features/live-test-observations/README.md`; keep the note that the doc was intake only.
  - Decide what to do with the trial's target repository name (in about 23 files) and `design/story-pipeline-design.md`, that project's design doc: keep as real history, make generic ("a 9-step content pipeline"), or remove the design doc. *Decided: keep as real history.* Git history keeps the old text either way unless rewritten, which is out of scope.
- **Zero-cost demo:** `examples/demo/` with a scripted stand-in agent (like the test harness's stub) in its own `agents.json`, so `tools/jochi-loop --dry-run` and a full run work with no agent CLI. The run shows a failed pass and a retry, and a reviewer sending work back to an earlier step. The README quick start leads with it.
- **README front page** (about 100 lines):
  - A problem statement first: agents report success that is not real; jochi-loop gives every pass a fresh session, trusts only an external check, and leaves one auditable commit per pass. Then a short feature list.
  - A mermaid diagram of one pass: agent session, path enforcement, check, then retry, advance, send work back, or stop. A short real `progress.md` excerpt and `Stopped:` line.
  - Context for the jargon: a link to the original Ralph loop technique, which CLIs the bundled `codex`, `claude` and `agy` agents are, and where the name comes from. *Open: what "jochi" refers to.*
  - **Engineering highlights**, each linking its decision record in `LESSONS.md` where one exists: the check's exit code is final, one commit per pass with the commit-subject audit, atomic state writes, killing whole process groups, git worktree isolation with attribution, the conservative overlap check on `writes`, the undo that works with a read-only `.git`.
  - **Real-world results:** the live trial on a 9-step pipeline found 22 issues, each fixed with a regression test and a written decision. Say plainly what real runs proved (single worker) and what only the test suite proves (concurrent steps).
  - **How it was built:** one line on the story-by-story process with AI coding agents under a written spec (`features/`, `AGENTS.md`).
  - Supported platforms: the minimum Python version as CI verifies it (the code needs at least 3.9), and POSIX only (process groups), Windows unsupported.
- **Reference docs:** move the CLI table, stop reasons, findings contract, concurrency rules, command steps, and `agents.json` details to `docs/reference.md`, linked from the README. Update every link into the moved sections (README, setup skill, issue files).
- **CI:** a GitHub Actions workflow that runs the four verification commands from `AGENTS.md` on push and pull request across a Python version matrix, and fails if `.jochi/` is left behind. README badges for CI, license, and Python versions.

## Out of scope

- Rewriting git history, including the commit author email.
- Packaging (`pyproject.toml`, PyPI); the CLI stays `tools/jochi-loop`.
- Windows support.
- Behavior changes to the runner.

## Exit criteria

- Open decisions above are recorded in this file.
- `examples/demo` runs to `complete` from a fresh copy with no agent CLI installed, with a retry and a send-back visible in `progress.md`; a test covers it and the commit audit runs on it.
- CI is green on every Python version in the matrix.
- Every README and `docs/reference.md` link resolves (a test or a script checks the anchors).
- A read-through by someone new to the project: they can say what it does, run the demo, and find the reference, using only the README.
- The four verification commands pass and leave no `.jochi/`.

## Progress

Done (documentation):
- README rewritten as a front page: problem statement, mermaid diagram, features, quick start, an example run, engineering highlights with decision links, real-world results, how it was built, and the requirements and platforms.
- The reference material moved to `docs/reference.md`; no other doc linked into the moved README sections.
- The Google Doc ID removed from the live-test index.
- `AGENTS.md` names `docs/reference.md` as the user contract to keep current.
- `LICENSE`: MIT, linked from the README.
- Trial target name and `design/story-pipeline-design.md`: kept as real history (owner's decision, 2026-12-23); the README itself names no private project.
- CI: `.github/workflows/ci.yml` runs the four verification commands on push and pull request for Python 3.10 to 3.15 (coverage comparison on 3.14 only, the baseline's version) and fails if `.jochi/` is left behind. README badges for CI, license, and Python versions; the README states 3.10 as the minimum.

Still open:
- What "jochi" refers to, for the README.
- `examples/demo` with a stand-in agent, then lead the quick start with it.
- A link check for README and reference anchors.

## Stories

*To be broken down as the remaining items start.*
