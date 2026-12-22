# PAF Architecture

This document is the single source of truth for the design decisions of the Personal Agentic Factory (PAF) and the reasons behind them. All agent definitions, skills, and hooks must follow it without re-deciding what is settled here.

PAF splits responsibilities cleanly:

- **Skills own the workflow** — sequencing, human approval gates, and all external I/O (GitHub via `gh`, git state, running tests, posting results).
- **Agents own the cognitive work** — code analysis, synthesis, review — each with a defined tool scope and a model suited to its task.
- **The human owns the decisions** — the factory accelerates and structures the work; it does not replace judgement.

Every decision here has been verified against official Claude Code documentation or an established best practice — nothing is guessed. Where a decision depends on a specific Claude Code behaviour, the source is cited inline and collected under [Sources](#sources). Where a decision states no external source, its record says so.

**What this document holds — WHAT and WHY.** WHY — the decisions, their reasons, their sources, and the risks accepted with them — lives only here. WHAT PAF does — steps and their order, output formats, commands, the hook's rules as implemented — lives only in the file that runs it (a `SKILL.md`, an agent file under `agents/`, the hook, or a script), plus its human explanation: `docs/skills/<skill>.md` for a skill, `hooks/README.md` for the hook, `agents/README.md` for the agents, and `docs/authoring/*.md` for the agent and skill file formats. This document never restates WHAT: a record points to the file or skill step that implements it. Two copies are deliberate, because the runtime needs them: the output-contract block in every agent file (an `@import` does not expand in an agent body — [`agent-definition-format.md`](authoring/agent-definition-format.md)), and the strict-sourcing paragraph stated inline in every `SKILL.md`.

**Record format.** Decisions are short records, adapted from the Architecture Decision Record practice (23), grouped under the section and subsection headings. Each record has a bold title and these fields:

- **Decision** — what is decided, pointing to the file that implements it.
- **Why** — the reason.
- **Source** — the numbered source(s) below, the issue that decided it, or "PAF design choice; no external source."
- **Accepted risk** — only when one exists.

A record contains no step-by-step flow, no output format, and no command line.

---

## 1. Agents

**Specialist agents, no roster**

- **Decision:** A PAF agent is a specialist subagent owning one cognitive responsibility, with a tool scope (§3) and a model suited to its task. Agents are caller-agnostic (§2) and all follow the output contract (§4). This document keeps no roster: each agent is self-describing in `agents/<name>.md`, and how to author one is in [`agent-definition-format.md`](authoring/agent-definition-format.md).
- **Why:** The files in `agents/` are the current set; a roster here would be a second statement of it.
- **Source:** PAF design choice; no external source.

### Model selection

**Aliases, not pinned IDs**

- **Decision:** Each agent declares its `model` as an alias (`haiku`, `sonnet`, `opus`), never a pinned ID, in its own file under `agents/`.
- **Why:** Model upgrades then apply automatically.
- **Source:** (1)

**Choose by reasoning and the cost of a miss**

- **Decision:** An agent's model is chosen by how much reasoning the work genuinely requires and how expensive a miss is once it propagates downstream, not by a coarse verb list. **Mechanical / I-O-bound, no reasoning** work (e.g. reading and summarising files; running tests, or a UI check, and reporting pass/fail) gets the cheapest capable model (currently `haiku`); one narrow discriminator inside otherwise mechanical work does not by itself lift an agent to mid-tier. Work that **requires reasoning, judgement, or interpretation** (planning, building, synthesis, checking work against a spec) gets the mid-tier model (currently `sonnet`). The top model (`opus`) is reserved for work that genuinely needs the deepest reasoning, or where a miss is uniquely expensive — it is never the default. There are two such cases. **Validating** an approach against authoritative documentation *and* the repository before it enters the build pipeline: a miss happens **before** there is any built work for a later reviewer to catch it; where it runs and how its `error` findings are handled is the `issue-validator` escalation (§5). **Reviewing** the implemented code is the second case (Code reviewers on the top model, below).
- **Why:** Mechanical agents often run at the start of every flow, or repeatedly inside a fix loop, so keeping them cheap matters. A defect missed during validation propagates into everything built after it. The tiering itself is a PAF design choice.
- **Source:** (1)

**Code reviewers on the top model**

- **Decision:** The five code reviewers of `implement-issue`'s deep review run on `opus`; `senior-engineer-reviewer` keeps it in `check-out`'s safety net. As implemented: the `model` field of each reviewer's file under `agents/`.
- **Why:** The deep review is the last automated look before the code reaches the team, so a defect it misses costs a full MR/PR round with the team: in a real Django + Vue run, seven defects reached the merge request past the reviewers (#180). Agents are a small share of a run: in the measured #151 run the main thread was EUR 2.91 of EUR 3.41, so all agents together were at most about 15%. Opus 5.5 costs twice Sonnet 5.5 per token(13), so moving the reviewers adds at most about that share again from the per-token price alone, before the extra tokens of caller tracing (Accepted risk) — small against one more review round with the team. Run time: measured on Claude Code 2.1.327, one `opus` review of this change with the caller-tracing task finished in 56 s with 20 tool calls, far inside the helper's 600 s budget (§2, Headless agent runs). This is a lower bound: the change was mostly Markdown, with little code to trace, so a code-heavy change will run longer.
- **Source:** (1) (13), #151, #180, the measured run above.
- **Accepted risk:** Tracing callers by search on the top model lengthens a reviewer run and adds tokens; a run stopped at the helper's budget falls back to an Agent-tool re-run (§2, Headless agent runs), paying for both.

### Agent categories

**Categories drive scope and payload**

- **Decision:** Agents fall into a few stable shapes — Synthesis, Builder, Review / validation, Verification — and the category drives the agent's tool scope (§3) and its output field usage (§4, Field usage by agent category).
- **Why:** Scope and payload follow from the shape of the work, so they are derived from the category rather than decided agent by agent.
- **Source:** PAF design choice; no external source.

**Synthesis**

- **Decision:** Produces a document (e.g. an issue) as text. Read-only.
- **Why:** Its product is text returned in the output contract, so it needs no write access.
- **Source:** PAF design choice; no external source.

**Builder**

- **Decision:** Edits files, writes tests, runs commands — read + write, project-confined. Given a plan, a builder implements it as decided; given review findings, it triages them, and the triage is bounded by the issue, never widens the work, and is reported applied-vs-skipped with reasons. A finding that contradicts an explicit decision or out-of-scope item in the issue is skipped whatever its severity; a factual or self-consistency defect is applied whatever its severity. The builder also sweeps: a change to a fact, rule, or name stated in several places is made in all of them. The rules as implemented are in `agents/full-stack-dev.md` (Input, Task, Output).
- **Why:** The issue body is the scope the developer approved, and severity cannot override it. Triage fixes defects and never extends the feature. Severity grades impact, while a factual or self-consistency defect is a correctness defect regardless of it. The sweep keeps an edit from leaving the repository self-contradicting, and it is not a widening: it restates the *same* change elsewhere rather than adding a different one.
- **Source:** PAF design choice; no external source.

**Review / validation**

- **Decision:** Inspects implemented code, or checks a proposed approach against authoritative sources **and the repository it targets**, and reports findings. Read-only, plus read-only repo search and, for validating against external documentation, web lookup (§3). Code reviewers treat what the issue explicitly decides or places out of scope as settled, not a finding; a defect in how such a decision was implemented still is. As implemented: the shared review input (§4, Input delivery) and `skills/paf-shared/paf-review-input.py`.
- **Why:** The issue body is the scope the developer approved, as for the Builder.
- **Source:** PAF design choice; no external source.

**Verification**

- **Decision:** Runs tests (and, for a UI change, the project's UI check) and reports pass/fail. Read + execute, no writes.
- **Why:** It checks the work and never changes it.
- **Source:** PAF design choice; no external source.

**No I/O agent**

- **Decision:** There is intentionally **no `github-*` or I/O agent**; GitHub and git interaction is owned by the skill (see [Section 2](#external-io-and-vcs-state-are-skill-owned)).
- **Why:** GitHub and git interaction is mechanical, not cognitive.
- **Source:** PAF design choice; no external source.

---

## 2. Skill-to-agent orchestration

### Orchestration model

**The orchestrator is the main conversation**

- **Decision:** The orchestrator is always the main conversation (the skill), never a subagent. The skill runs in the main thread, chains agents from there — each agent returns its result to the main thread, which passes the relevant context into the next agent's prompt — and owns the human gates, external I/O, and cost accounting.
- **Why:** PAF is human-gated, and the human-gate tools — `AskUserQuestion` and plan mode — are main-thread-only: they are unavailable to subagents even when listed in `tools`, so a subagent orchestrator could not pause for a developer decision. The skill also owns all `gh`/git I/O and computes the run's cost from the transcript, both main-thread concerns (see [External I/O and VCS state are skill-owned](#external-io-and-vcs-state-are-skill-owned) and [Section 5](#5-loop-cap-escalation-and-cost-reporting)).
- **Source:** (2)

**No nested delegation**

- **Decision:** PAF does not use nested delegation: orchestration stays flat and in the main thread. Agents are single-responsibility specialists that do not orchestrate other agents — by choice, not by limitation.
- **Why:** Claude Code allows a subagent to spawn its own subagents, up to a fixed depth of five (as of v2.1.172). Nested agent hierarchies hide intermediate work from the developer, from the human gates, and from cost attribution — the opposite of PAF's human-control design.
- **Source:** (2)

**Explicit invocation by name**

- **Decision:** Each agent is invoked explicitly by name (via the Agent tool / `@agent-<name>`, or, in `implement-issue`, as a headless `claude -p --agent <name>` run — Headless agent runs, below), never by autonomous natural-language delegation.
- **Why:** Explicit invocation guarantees the named subagent runs; natural-language naming only lets Claude decide whether to delegate.
- **Source:** (3)

**Sequencing is prompt-based**

- **Decision:** A skill's fixed sequence is enforced by explicit, imperative instructions in its `SKILL.md`, executed by the main-thread model, so skills are written imperatively, not suggestively. The body shape is in [`skill-definition-format.md`](authoring/skill-definition-format.md).
- **Why:** Claude Code skills are prompt-based — there is no harness-level deterministic state machine to enforce a sequence.
- **Source:** PAF design choice; no external source.

**Agents are caller-agnostic**

- **Decision:** An agent definition never references a specific skill — not by name and not by behaviour — and never names another agent. Its prompt describes only what it receives and what it returns, never who invokes it or where it sits in a pipeline.
- **Why:** Agents are reusable specialists: any caller may invoke any agent — a skill, or a developer directly (e.g. `@code-simplifier review the current branch`). An agent operates solely on the input it is handed and the output contract it returns.
- **Source:** PAF design choice; no external source.

#### Plan mode for the plan→build phase (`implement-issue`)

**Plan→build in the main thread**

- **Decision:** A deliberate exception to "cognitive work is delegated to agents": in `implement-issue` the plan→build phase runs in the main thread through native plan mode — explore, plan, approve at `ExitPlanMode`, and build in one context — not as a separate planner agent handing off to a separate builder agent. Implemented in `skills/paf-implement-issue/SKILL.md`, steps 4–7; what the plan may contain beyond the issue is in §5. Validation (`issue-validator`) and verification (`implementation-verifier`) remain delegated agents.
- **Why:** Two subagents do not share context: the builder starts cold, re-reads the repo, and reconstructs file state to re-derive edits the planner already worked out — exploration happens twice and the "plan" carries intent rather than concrete edits. One context means an approved plan applies in seconds. `EnterPlanMode`/`ExitPlanMode` are main-thread-only tools, which is why this lives in the skill's main thread. Validation and verification do not sit on the plan→build cold-context boundary, so their isolated contexts cost nothing there.
- **Source:** (2)
- **Accepted risk:** The build phase's file writes are main-thread writes, so they are not subject to the hook's agent-scoped project-path containment (§3) — a residual risk documented in §3, compensated by the native read-only plan phase and the `ExitPlanMode` approval gate that precede any write.

**Turn discipline in the plan→build phase**

- **Decision:** The skill instructs the plan→build phase to keep both turn count and main-thread context size down — batching independent calls, not re-reading, and keeping search output small — never at the cost of a read or a sweep the plan needs (`skills/paf-implement-issue/SKILL.md`, steps 4 and 7).
- **Why:** This phase is the factory's longest main-thread stretch. Every turn resends the whole conversation, and everything that enters the main-thread context is billed as a cache write and then as a cache read on every later turn, so both the number of turns and the size of what enters the context multiply cost. A measured run spent 30% of its cost on main-thread cache writes, with the same sweep run three times and three large saved tool outputs read back whole.
- **Source:** (13), (14)

**End-of-run call in `implement-issue`**

- **Decision:** On a success, worktree detection, the fingerprint record, the snapshot save and the cost record run as one Bash call; failure hand-offs keep worktree detection as a call of its own. As implemented: `skills/paf-implement-issue/SKILL.md`, steps 12–13.
- **Why:** The four are independent bookkeeping, and every extra turn resends the whole context — about EUR 0.04–0.05 per turn at the end of the measured #151 run (40 turns, 84k–194k tokens). Earlier steps (the QA changed-paths listing, set-up file removal, branch creation) stay separate because they must follow checks that can create files, or must succeed before edits land.
- **Source:** (13), (14)
- **Accepted risk:** The cost record runs before the hand-off is printed, so the hand-off's output tokens fall into the final turn, which the record could never price (it already holds the cost summary).

**The main-thread sweep**

- **Decision:** The main-thread implementer carries the builder's sweep obligation (§1, Builder): a fact, rule, or name the change touches is updated in every place the repository states it, located while planning and applied with the rest of the approved plan. In the review-fix loop the delegated builder agent carries it.
- **Why:** The sweep is inherent to authoring a change, so it binds whichever owner authors it — here the main-thread plan→build path, the dominant authoring path and the one that writes the plan's edits. The `ExitPlanMode` gate is where the developer sees the swept occurrences before any write.
- **Source:** PAF design choice; no external source.

**The main-thread impact trace**

- **Decision:** Plan mode traces the impact of every change and reuses an existing project helper before adding new logic, and the developer sees the result at the approval gate. As implemented: `skills/paf-implement-issue/SKILL.md`, steps 4–5.
- **Why:** The sweep catches restated facts, not behaviour. In a real Django + Vue run, seven defects reached the merge request; most were impact defects visible by searching who calls, reads or handles what the plan changed, and one a hand-written check duplicating an existing property. Planning is the earliest and cheapest point to find them: before any code exists, in the context that will build the fix, and in front of the developer at the approval gate. The deep reviewers trace callers too (§1, Code reviewers on the top model), but only after the code is built.
- **Source:** #180, #182, the measured run above.
- **Accepted risk:** The trace adds searches and plan length to the main thread, the most expensive part of a run (§2, Turn discipline in the plan→build phase); search output stays at `file:line` or counts.

**The review tail, and why there are two fix-owners**

- **Decision:** The deep review — rounds of the review agents, a builder agent's triage of their findings, and re-verification (§5, Review rounds) — sits in `implement-issue`, before the hand-off, not in `check-out` (`skills/paf-implement-issue/SKILL.md`, steps 9–11). Its two fix loops have two owners: the verify-fix loop stays in the main thread, and the review-fix loop is delegated to a builder agent. The acceptance loop that closes the run (§5) stays in the main thread. `implement-issue` owns producing correct, clean, reviewed code; `check-out` owns confirming and shipping it (§5).
- **Why:** A deliberate reversal of the original sequencing: placed in `check-out`, the automated review ran after the developer's manual review of the implemented code, so its fixes changed code the developer had already signed off, forcing them to re-review and re-test it. Reviewing before the hand-off means the manual review lands on already-reviewed-and-fixed code. The two owners follow one rule — keep work in-context when losing the context would cost re-derivation, delegate it when it would not. The verify-fix loop repairs the build itself, and that context still holds the plan and the exact edits, so a cold builder agent would only re-derive them. Applying a discrete list of findings is not a re-build: each finding names its own location and remedy, so nothing must be re-derived; delegating it also returns those writes to the hook's agent-scoped path containment (§3). An unmet acceptance criterion is a gap in executing the approved plan, so the main thread that holds the plan fixes it.
- **Source:** PAF design choice; no external source.

**Headless agent runs in `implement-issue`**

- **Decision:** `implement-issue` starts `issue-validator`, `implementation-verifier`, the five reviewers and `quality-assurer` as headless `claude -p --agent <name>` runs. All agents of one step start from one Bash call, through `skills/paf-shared/paf-headless.py`. The agents, their prompts and inputs, the output contract and its parsing stay the same. `full-stack-dev` stays on the Agent tool. Each run that is stopped, fails, or hits a permission denial is re-run once through the Agent tool; a run that exits non-zero names its error text in the fallback reason. A missing or signed-out `claude`, or one whose sign-in cannot be checked, stops the run at step 1: there is no whole-run fallback. `review` starts its reviewers and `quality-assurer` the same way. `create-issue` and `check-out` keep the Agent tool. As implemented: the "Starting agents" section of `skills/paf-implement-issue/SKILL.md` and `skills/paf-review/SKILL.md`, and the helper.
- **Why:**
  - A background subagent's result reaches the main thread as a notification in a later turn(2), and every turn re-sends the whole context. In the measured #151 run (EUR 3.41, of which the main thread was EUR 2.91, with 40 main-thread turns and 84k–194k tokens of context), 9 turns did nothing but react to an agent finishing, at about EUR 0.42. Headless runs started from one Bash call come back as one tool result, in the turn that started them. Measured, two reviewers ran in parallel in about 22 s at about the same cost as Agent-tool subagents.
  - `full-stack-dev` edits files, so a stopped or failed headless run would leave half-applied edits for its fallback re-run.
  - `claude` is found on `PATH`, which is documented. The undocumented `CLAUDE_CODE_EXECPATH` is not used.
  - **Sign-in.** The desktop app authenticates apart from the standalone CLI, so `claude` on `PATH` can be signed out, or absent, while the app works. A whole-run fallback to the Agent tool then hid the failure: every headless run from 2026-12-02 on fell back silently (48 runs, #188), paying extra main-thread turns and bringing back permission prompts. `claude auth status` exits 0 when signed in and 1 when not(32), so the probe stops on exit 1; a check that fails, times out or exits otherwise stops too rather than guessing. A run's own error text goes into its fallback reason so a single failure explains itself.
  - **Timeout.** A foreground Bash call that reaches its timeout moves to the background, and is not stopped(12). Its timeout applies to the whole call. The effective maximum is the larger of `BASH_MAX_TIMEOUT_MS` (default 10 minutes) and `BASH_DEFAULT_TIMEOUT_MS`(31). The helper reports that limit, the skill passes it as the call's timeout, and the helper stops its own runs before the limit is reached, so the call never moves to the background.
  - **Permissions.** Each run starts with `--permission-mode dontAsk`, `--permission-prompts none`, and `--allowedTools` set to the agent's `tools` list(30)(32). A CLI permission mode overrides the user's `defaultMode`, so the run is prompt-free and limited to the agent's tools whatever mode the user's settings name. Anything that would still prompt — the hook's `ask` — is denied and listed in the result's `permission_denials`. That is a fallback, so the developer gets the same prompt as today.
  - **Same input.** An `--agent` session loads the project instructions and auto memory as an Agent-tool subagent does, but starts without the git status snapshot(2). The helper therefore builds the same snapshot from git and appends it to the system prompt. The prompt itself is unchanged.
  - **Cost.** Each run is a session of its own(31), so its id is fixed with `--session-id` before it starts. A run stopped with SIGTERM records no result(30) but is still priced (§5, Measured from the transcript).
- **Source:** (2) (12) (30) (31) (32), #151, #154, #188. Verified empirically on Claude Code 2.1.327, in the desktop app with the hook installed:
  - With the CLI signed out, `claude auth status` exited 1, and `claude -p --output-format json` exited 1 in about 100 ms with nothing on stderr and its error text in `result`.
  - An out-of-root `Read` by a headless reviewer was denied and listed in `permission_denials` of `--output-format json`, which is not stated for that format.
  - In a headless `full-stack-dev` session with `defaultMode: plan` in its settings, `git stash list` was denied by the hook ("Agents never change git state"), while `python3 -c "print(42)"` ran.
  - A headless reviewer and an Agent-tool subagent both reported the project `CLAUDE.md` and the auto memory index in their context. Only the subagent had the git status snapshot, and with the helper's appended snapshot the headless run had it too.
  - SIGTERM, SIGINT and SIGHUP to the helper, and SIGKILL of the shell that ran it, each left no `claude --agent` process.
  - A run's transcript was persisted as `~/.claude/projects/<project>/<session-id>.jsonl`.
- **Accepted risk:**
  - **Interrupts are handled by the helper, not by Claude Code.** How a developer interrupt of a Bash call signals its process tree is undocumented. The runs stay in the helper's process group, so a signal to the call's whole process group — a SIGKILL included — reaches them too. A run in a group of its own survived exactly that, verified. The helper stops each run's whole process tree, read from `ps` before signalling (SIGTERM, then SIGKILL), so the commands an agent started die with it. It stops its runs on SIGTERM, SIGINT and SIGHUP, and when its parent shell disappears. A SIGKILL sent to the helper alone would leave its runs to finish on their own.
  - **The git status snapshot is rebuilt, not native.** It carries the fields a subagent's snapshot showed when observed (current branch, the `origin` default branch, git user, short status, the last five commits). Claude Code's own derivation of these fields is undocumented, and the snapshot sits in the system prompt instead of the first message.
  - **A fallback pays twice.** A run that falls back is paid for both as a headless run and as an Agent-tool run.
  - **Large reports.** A step whose reports exceed Bash's output limit gets its output saved to a file, which the main thread reads back.

#### Main-thread readiness check (`init`)

**`init` compares in the main thread**

- **Decision:** A second deliberate exception to "cognitive work is delegated to agents": `init` compares the project instructions file against the content checklist in the main thread, without agents (`skills/paf-init/SKILL.md`). The deterministic part of the check (git, the `origin` host, the VCS CLI, the Claude Code version, which instructions file loads) is a stdlib script, `paf-shared/paf-readiness.py`, which reuses `paf-vcs` for the host and CLI rules so they stay single-sourced.
- **Why:** The comparison is by meaning (does the file name an exact test command and the base branch), which is cognitive work, but delegating it would buy nothing: an agent would start cold and re-read the same instructions file and template the main thread already holds. The skill needs the main thread anyway, to ask the developer through `AskUserQuestion` (main-thread-only) and to write the fix.
- **Source:** (2)
- **Accepted risk:** Like the plan→build phase, its writes are main-thread writes outside the hook's agent-scoped path containment (§3). They only happen after the developer picks a fix at the skill's single `AskUserQuestion`, and nothing is committed.

#### External I/O and VCS state are skill-owned

**Skill-owned external I/O**

- **Decision:** All VCS API calls (`gh`/`glab`), git state transitions (branch, commit, push), test-execution triggers, and result posting happen in the main thread / skill. Agents never call `gh`/`glab` or change git state — `full-stack-dev` edits files, but the skill owns branching, committing, pushing, and opening issues/MRs/PRs. The hook enforces it (§3).
- **Why:** Mechanical, side-effectful I/O must stay deterministic and auditable, so it lives in the orchestration layer, not inside non-deterministic LLM agents.
- **Source:** PAF design choice; no external source.

**Shared I/O helpers**

- **Decision:** Where the same `gh`/`glab`/`git` sequences recur across skills, they are factored into shared helpers in `paf-shared/` rather than duplicated or pushed into a dedicated agent.
- **Why:** The same as for skill-owned I/O: deterministic and auditable, in the orchestration layer.
- **Source:** PAF design choice; no external source.

**Posted text is never retyped**

- **Decision:** Text whose exact bytes matter is never retyped by the model after the fact. There are three such texts. The MR/PR cost section, which must be the cost helper's output verbatim, is posted from a file; how `check-out` builds and posts that file is its step 7 (`skills/paf-check-out/SKILL.md`). The original description of an issue `upgrade-issue-to-paf` upgrades is never handled by the model at all: `paf-vcs edit-issue --append` reads it from the provider and writes it back itself (**Append-only upgrade of an existing issue**, §5). Nor is the description of an issue whose acceptance criteria `check-out` ticks: the model only names the section, and `paf-vcs edit-issue --tick` does the rest (**Acceptance-criteria checkboxes ticked once confirmed**, §5). Only the main thread touches the cost section's file; agents receive content inline, or — the code reviewers — through the review input file, and the convention suggester through its own input file (§4, Input delivery). `create-issue` posts its body straight from a heredoc.
- **Why:** A heredoc retyped in a later turn can differ from its source. `create-issue` has no approval gate whose approved text a file would have to preserve.
- **Source:** PAF design choice; no external source.

**Where the posted file lives**

- **Decision:** The file lives in a private directory from Python's `tempfile.mkdtemp`.
- **Why:** It is cross-platform and readable only by its creator, and Python 3 is already PAF's one runtime dependency, so this holds on any OS. Two other locations were rejected. The session scratchpad that Claude Code offers the model appears in no documentation and has no skill substitution — the documented ones, such as `${CLAUDE_SESSION_ID}` and `${CLAUDE_SKILL_DIR}`, include no scratchpad path. `~/.claude/paf/` is a protected path, and writes there are never auto-approved.
- **Source:** (18) (17) (15)

**Why the posted file runs prompt-free**

- **Decision:** Writing, appending to, reading, and removing the temporary file needs no permission prompt; PAF relies on that.
- **Why:** A write, or an `>>`/`<` redirect, to a path outside the working directories is normally checked like a direct file write or read. But the hook returns `allow` for every main-thread call (§3), and a hook `allow` skips the prompt. The exceptions are ask/deny rules, protected paths, network paths, critical-path `rm`, and non-read-only calls in plan mode, and a temp directory hits none of them.
- **Source:** (16) (15). Verified empirically on Claude Code 2.1.303 with the hook installed: in auto mode, and headless in default permission mode, the whole sequence of creating the directory, a `Write`, a second `Write` overwriting without a `Read`, an append, a read, and removing the directory ran with no prompt and no `permission_denials`.

**VCS provider abstraction**

- **Decision:** The skills call one shared adapter, `skills/paf-shared/paf-vcs`, instead of `gh`/`glab` directly. It auto-detects the provider per project from the `origin` remote's host, matched exactly — `github.com` or `ssh.github.com` selects `gh`, `gitlab.com` or `altssh.gitlab.com` selects `glab`, and any other host fails clearly, with no silent fallback — and exposes provider-neutral verbs. The `glab` issue verbs name the project explicitly, taken from the `origin` remote; a GitLab merge request is created through glab's direct REST API call to `gitlab.com`, with the URL-encoded project path, and its number and URL are read from the parsed response. Self-hosted/custom-domain instances, SSH host aliases, and an explicit provider override are out of scope.
- **Why:** The two CLIs' flag differences are normalised in one place, so the skills stay provider-neutral. `ssh.github.com` and `altssh.gitlab.com` are each provider's documented SSH endpoint on port 443, so an origin cloned through them is the same project (34) (35). `glab` otherwise resolves the project from the git remotes after `~/.ssh/config` is applied, so GitLab's documented alternative-SSH-port setup makes it see `altssh.gitlab.com`, which it does not know, and fail; naming the project removes that dependency on the user's SSH configuration (36). `glab mr create` resolves the git remotes whatever its `-R` or `-H` say, so naming the project does not help it, while `glab api` with `--hostname` consults no remote (37) (40). The project path is URL-encoded because the REST API requires it for namespaced paths (39). The request body is one JSON document, because glab converts some `-f` field values (a title such as `[wip]` becomes a JSON array) (37). The number and URL come from the response's `iid` and `web_url`, not from searching the output for an MR URL, because the response echoes the description, which can itself hold MR-shaped URLs (38). `gh` resolves the project correctly under GitHub's equivalent setup, so it is left as is (verified empirically). A GitLab issue URL is recognised in the `/-/work_items/<n>` form as well as `/-/issues/<n>`, because GitLab now serves issues as work items and redirects `/issues/:iid` to `/work_items/:iid` (generally available in GitLab 18.10) (47), and `glab issue create` was observed printing the `work_items` form; the printed URL is kept as is, since both forms resolve to the same issue. A zero CLI exit with no URL found is reported as "probably created", because the CLI's success means the resource most likely exists and a blind retry would create a duplicate.
- **Source:** (34) (35) (36) (37) (38) (39) (40) (47). Observed in a real `glab issue create` run that printed a `/-/work_items/<n>` URL. Verified empirically with glab 1.97.0 against a local HTTP server: the request path keeps `%2F`, the JSON body arrives unchanged, piped output is uncoloured JSON, and a non-2xx response exits non-zero with the body on stdout.

#### Shared issue core (`create-issue`, `create-issues-from-epic`)

**Shared steps live in one core file**

- **Decision:** Steps that more than one skill runs live once, in a core file in `skills/paf-shared/` that each skill's `SKILL.md` references. `skills/paf-shared/issue-core.md` holds `create-issue`'s draft, parse, validate, resolve-findings and post steps with their split-run rules and their escalations; the skill's input, its first step (cost mark, split triage, clarity and decision gate), its cost reporting and the strict-sourcing paragraph stay in `skills/paf-create-issue/SKILL.md`.
- **Why:** Claude Code skills have no include or import syntax: a skill reaches another file only as a supporting file it references, loaded when used. PAF skills set `disable-model-invocation: true`, so one skill cannot run another through the Skill tool. Without a shared file, a second skill that needs the same steps could only copy them, and two copies drift apart.
- **Source:** (17); (54); #177.

**References one level deep**

- **Decision:** `SKILL.md` has Claude read the core and `skills/paf-shared/output-contract.md` itself, side by side; the core depends on no file that only the core links.
- **Why:** The Agent Skills best practices say to keep references one level deep from `SKILL.md`, and warn that Claude may only partially read a file referenced from another referenced file.
- **Source:** (54).

**The core carries no skill-specific value or path**

- **Decision:** The core holds no `${CLAUDE_SKILL_DIR}`, no `${CLAUDE_SESSION_ID}` and no skill name. The invoking `SKILL.md` supplies its inputs — whether the run is split, the per-part input for `issue-writer`, the shared-files directory path the core's commands use, and the re-run command — and keeps every command that names the skill (the cost mark and record).
- **Why:** The skills docs document the substitution of those variables in skill content and in `allowed-tools` Bash rules only, not in a supporting file read later. A literal `${CLAUDE_SKILL_DIR}` left in the core would not match the skill's substituted `Bash(${CLAUDE_SKILL_DIR}/../paf-shared/paf-vcs *)` rule, and the shell would expand the unset variable to `/../paf-shared/paf-vcs`. A path written in `SKILL.md` arrives substituted (verified empirically: an installed PAF skill's content reaches the model with the absolute path in place), so a command composed from it matches the rule exactly as before. Keeping skill names out of the core lets any skill run it with no per-skill branch.
- **Source:** (17); empirical check above.

**`create-issue` and `create-issues-from-epic` run the core**

- **Decision:** `create-issues-from-epic` runs the core as `create-issue` does, supplying the epic's list as its split. `upgrade-issue-to-paf` keeps its own steps and does not use the core.
- **Why:** `create-issues-from-epic` differs from `create-issue` only in its input, split, epic attachment and cost reporting, so it needs exactly the core's steps; a copy would drift (above). `upgrade-issue-to-paf`'s pipeline differs: it drafts only an appendix, has its own resolve routes, asks only when it drafted the criteria, and appends to an issue instead of creating one.
- **Source:** #177; #178.

### Human interception model

**The skill boundaries are the primary gates**

- **Decision:** The factory's main skills — `create-issue` → `implement-issue` → `check-out` — are three separate, developer-invoked skills, not a single end-to-end skill. The developer reviews the result of each before running the next: the posted issue (or the linked issues of a split run), the implemented code and tests, and the MR/PR, which they merge. This trip is fixed: further skills may be added alongside it, but the main skills and their order do not change.
- **Why:** This three-way split is the human-control architecture: the gaps between the main skills are the mandatory review gates.
- **Source:** PAF design choice; no external source.

**Three skill kinds: setup, core, helper**

- **Decision:** Every PAF skill is one of three kinds. **Setup** — `init`, run once per repository before the pipeline. **Core** — the three main skills above, the end-to-end workflow in their fixed order. **Helper** — a developer-invoked skill for one specific purpose, outside the pipeline; a helper that invokes no agents does not report cost, and one that invokes agents reports it like any other skill (§5). The installer lists the skills in these three groups: `init` and the core skills are named in `scripts/install.sh`, and every other installed skill is listed as a helper automatically; no frontmatter field records the kind.
- **Why:** The main skills and their order do not change (above), so naming them costs no maintenance, and a skill that is neither setup nor core is a helper by elimination. A frontmatter field would be a second place to state what the installer already knows.
- **Source:** PAF design choice; no external source.

**In-skill interception mechanisms**

- **Decision:** A skill may also pause mid-run for developer input through two mechanisms: a plan-approval pause (the skill presents a plan and waits for explicit confirmation before implementing) and a structured decision through `AskUserQuestion` (e.g. choosing between two viable approaches, or resolving an ambiguity the skill must not decide alone). How many in-skill interceptions a skill has, and where, belongs to the skill: its `SKILL.md`, and the "Human interception points" section of its `docs/skills/` page. The architecture defines only the mechanisms.
- **Why:** Both mechanisms are main-thread tools, available to the skill but not to subagents.
- **Source:** (2)

### Per-skill orchestration maps

**Each skill's flow lives with the skill**

- **Decision:** A skill's flow, diagram, and diagram legend live on its own page under `docs/skills/`, and its `SKILL.md` is what runs; this section only points to them. The project instructions (`CLAUDE.md` or `AGENTS.md`) are loaded automatically into the main thread and into every agent ([Section 6](#6-project-instructions-as-the-single-source-of-project-context)), so no flow passes them explicitly.
- **Why:** A flow restated here is a second copy of behaviour that the WHAT/WHY rule (introduction) keeps only in the file that runs it and its human page.
- **Source:** #124, #125.

#### `init`

Implemented — see [`docs/skills/init.md`](skills/init.md) for the current flow and explanation. It is a setup and health check run before the main skills, not part of the feature pipeline.

#### `create-issue`

Implemented — see [`docs/skills/create-issue.md`](skills/create-issue.md) for the current orchestration diagram and explanation.

#### `implement-issue`

Implemented — see [`docs/skills/implement-issue.md`](skills/implement-issue.md) for the current orchestration diagram and explanation.

#### `check-out`

Implemented — see [`docs/skills/check-out.md`](skills/check-out.md) for the current orchestration diagram and explanation.

#### `upgrade-issue-to-paf`

Implemented — see [`docs/skills/upgrade-issue-to-paf.md`](skills/upgrade-issue-to-paf.md) for the current orchestration diagram and explanation. It is a helper skill, not part of the feature pipeline.

#### `create-epic`

Implemented — see [`docs/skills/create-epic.md`](skills/create-epic.md) for the current orchestration diagram and explanation. It is a helper skill, not part of the feature pipeline.

#### `create-issues-from-epic`

Implemented — see [`docs/skills/create-issues-from-epic.md`](skills/create-issues-from-epic.md) for the current orchestration diagram and explanation. It is a helper skill, not part of the feature pipeline.

#### `review`

Implemented — see [`docs/skills/review.md`](skills/review.md) for the current orchestration diagram and explanation. It is a helper skill, not part of the feature pipeline.

#### `report-paf-problem`

Implemented — see [`docs/skills/report-paf-problem.md`](skills/report-paf-problem.md) for how it works. It is a helper skill, not part of the feature pipeline, and invokes no agents.

---

## 3. Tool access scope per agent

### Enforcement model (three layers)

**Three enforcement layers**

- **Decision:** Tool restriction is enforced in three layers. (1) **Advisory (system prompt):** the agent's prompt describes its role and what it should not do — guidance only, which the model may ignore, so not an enforcement layer. (2) **Native, coarse (frontmatter):** each agent's `tools` allowlist, real harness-level enforcement at the **whole-tool** granularity — a tool the agent does not have is genuinely unavailable. (3) **Hook, granular (`PreToolUse`):** one centralized hook, `hooks/PreToolUse-agent-guard.py`, is the factory's **allow+deny authority**: it allows the factory's vetted calls, denies the sub-tool restrictions frontmatter cannot express, and gives no decision on anything it does not recognize. Its rules as implemented are explained in `hooks/README.md`.
- **Why:** Only layers 2 and 3 are enforced by the harness. Allowing a vetted call is what makes a run autonomous *between* the deliberate human gates: without it, every permitted call falls through to a prompt, because frontmatter `allowed-tools` grants are per-turn and do not cover subagents' tool calls. Deferring on what the hook does not recognize keeps Claude Code's normal permission prompt as a human safety net.
- **Source:** (4) (7)

**Why the hook is required and not redundant**

- **Decision:** The sub-tool restrictions live in the `PreToolUse` hook (layer 3), not in frontmatter.
- **Why:** Frontmatter can allow or deny a tool *as a whole* but cannot restrict it conditionally. Agents granted Bash (no external I/O, no git-state changes), and `full-stack-dev` (project-path-only writes), need command- and path-level rules that only a `PreToolUse` hook inspecting `tool_input` can apply.
- **Source:** (4) (7)

**How the hook identifies the active agent**

- **Decision:** The hook identifies the calling agent by the `agent_type` field of the hook payload, which carries the agent's `name`. When the field is absent, the call is the main thread's (the orchestrating skill); an empty or unknown `agent_type` is never treated as the main thread (`hooks/README.md`).
- **Why:** `agent_type` is the documented, native mechanism, so no environment variable or prompt-header sentinel is needed, and it is omitted entirely for the main thread.
- **Source:** (7) (5), #44.

**The hook governs only PAF's own agents**

- **Decision:** The hook decides only for PAF's own agents, named in one explicit set in the script (`PAF_AGENTS`). An agent whose `agent_type` is not in it — a Claude Code built-in such as `general-purpose` or `Explore`, or the user's own — gets no decision.
- **Why:** PAF then behaves for those agents as if it were not installed.
- **Source:** #122.

**One centralized hook script, registered by frontmatter**

- **Decision:** The whole policy lives in one script, keyed on `agent_type`. The PAF skills and every PAF agent register that same script through an identical frontmatter `hooks` block that only points at the script and holds no policy (the block is in `hooks/README.md`, Registration). The hook is not in the user-level `settings.json`: the installer writes no settings entry and, on upgrade, removes the one an earlier version wrote (`scripts/install.sh`). The registered command reaches the installed script through the shell's expansion of the Claude config directory, so no install-time rewriting of the files is needed.
- **Why:** A settings hook runs in every session of every project: there it answered `allow` to every main-thread call — piping a download into a shell, a recursive delete of a home folder, a write to a shell profile — in sessions that never ran PAF, and applied PAF's agent rules to agents that are not PAF's. A shell-form hook command runs via `sh -c`, which expands variables(21), and the default expansion is the same config directory the installer writes to; a relative path or `${CLAUDE_SKILL_DIR}` is not documented to work in a hook command(17)(21).
- **Source:** (21) (17), #122.
- **Accepted risk:**
  - **The skill's hook outlives the skill.** It stays registered for the rest of the session(21), so after a PAF skill finishes, that one session's main thread stays prompt-free under the hook's unconditional `allow`. A new session starts without it.
  - **Several copies per main-thread call.** Each skill's copy of a handler stays separate; only identical settings-file handlers are deduplicated(21). In a session that invoked several PAF skills, every copy runs on each matching main-thread call, in parallel. Each is the same script and returns the same decision.
  - **A hook script that cannot be reached blocks.** If the registered command cannot open the script (not installed, a partial install, or `CLAUDE_CONFIG_DIR` set differently from the installer's), `python3` exits 2 (verified: running it on a nonexistent file exits 2), and exit 2 from a `PreToolUse` hook is a blocking error. Every matched call of that skill or agent is then blocked, the main thread's included, rather than falling back to normal prompts. The failure is loud and is fixed by re-running the installer. A fail-open wrapper is not built: it would hide a broken install and add a second script to the policy.
  - **The managed-settings lock.** When managed settings list `hooks` in `strictPluginOnlyCustomization`, a personal skill keeps no frontmatter hooks and loses its `allowed-tools` pre-approval(21)(17), so PAF's skills run without their hook and grants and fall back to normal permission prompts.

**Where the hook runs (verified empirically)**

- **Decision:** The PAF agents register the hook themselves, alongside the PAF skills. So, in a session where no PAF skill was invoked, the hook never runs for the main thread or for agents that are not PAF's, and a **PAF agent is governed by the agent rules wherever it runs**, also in a session where no PAF skill was invoked.
- **Why:** The docs say a skill's hooks stay registered for the rest of the session once it is invoked, and a subagent's run only while that subagent runs(21), but not whether a skill's hook also fires inside the subagents spawned in that session. Tested, it does not, so an agent relying on the skill's registration would run unguarded.
- **Source:** (21) (22), #122. Verified empirically on Claude Code 2.1.323 with `claude -p`, a logging hook, and a scratch project:
  - A skill-frontmatter `PreToolUse` hook fired for the main thread's calls from the skill's own turn on, and did **not** fire for the calls of a subagent the session spawned (the subagent's `Bash` call ran and was not logged).
  - An agent-frontmatter hook fired for that agent's own calls, with `agent_type` set, also in a session where no skill was invoked, and not for the main thread's calls. (The agent was passed with `--agents`; hooks of user-level agents in `~/.claude/agents/`, where PAF installs, and of `--agents` definitions run without workspace trust, while a project agent's need it and a `-p` run does not grant it(22).)
  - The registered command expanded to `$HOME/.claude` with `CLAUDE_CONFIG_DIR` unset and reached the installed script; the unit tests run it through `sh -c` with the variable set and unset.
  - In a session where no skill was invoked, neither the main thread's calls nor a `general-purpose` subagent's reached the hook.
  - In a headless `claude -p --agent <PAF agent>` session (Claude Code 2.1.327, §2, Headless agent runs), the agent's own hook fired with `agent_type` set and applied the agent rules: it denied a git-state command and asked on an out-of-root read. A headless run's transcript sits at `<project>/<session-id>.jsonl`, so its saved tool results are found as a main session's are.
- **Accepted risk:** An agent from a higher-priority scope (managed, `--agents`, project) with the same name as a PAF agent replaces PAF's definition(22) and so runs without PAF's hook.

### Scoping an agent

**Default-deny allowlist, derived from the agent's category**

- **Decision:** An agent's tool scope is declared as a `tools` **allowlist** containing only what its job needs; every other tool — including all MCP tools — is denied by omission. The allowlist is derived from the agent's category (§1):
  - **Synthesis / review / validation** → `Read` only; plus `WebSearch`, `WebFetch` only if the job needs external lookups; plus `Grep`, `Glob` when the job requires validating claims against the codebase, or checking a change against it (e.g. finding the nearest existing pattern), rather than reading paths it is already given. Every code reviewer needs them: its review input holds only the changed line ranges (§4, Input delivery), so finding the callers, readers and writers of what changed, its tests elsewhere, or an existing project helper takes a search. The hook path-contains an agent's reads, and a reviewer reads the review input file with `Read` only, since its `Grep`/`Glob` there gets `ask` (Project-path containment of reads, below).
  - **Builder** → also `Edit`, `Write`, `Bash`; the hook confines `Edit`/`Write` to the project root, and `Bash` carries no path restriction (Build/test Bash, below).
  - **Verification** → also `Bash` for running tests and the UI check command; no `Edit`/`Write`.

  Each agent's exact allowlist lives in its file (`agents/<name>.md`); the architecture keeps no per-agent table.
- **Why:** The allowlist is default-deny: only what is listed is available, so a tool added to Claude Code later is unavailable until an agent lists it. Deriving it from the category ties the scope to the shape of the work (§1, Categories drive scope and payload). With `Read` only, a code reviewer could not answer who else reaches a change: four of the seven defects that reached a real merge request were such questions — an existing failure handler made reachable by a new rejection, refreshes and async callbacks clearing shared state, an access check that let a deleted record through (#180).
- **Source:** (4), #180.

### Hook enforcement policy (layer 3)

**Policy here, command patterns in the hook**

- **Decision:** This document fixes the hook's *policy patterns*; the exact command patterns are an implementation detail of the hook (`hooks/PreToolUse-agent-guard.py`, explained in `hooks/README.md`). Which pattern applies to an agent follows from its scope (Scoping an agent). The hook allows each vetted call, denies the forbidden ones, and defers the rest.
- **Why:** The rules as implemented live only in the file that runs them and its human explanation (introduction).
- **Source:** #124.

**One explicit agent set in the hook**

- **Decision:** The hook holds one short explicit name set, `PAF_AGENTS`, every PAF agent. Adding an agent means one line in it plus the hook block in its frontmatter; every other pattern needs no change.
- **Why:** Every PAF agent that holds Bash gets the same Bash rules (Build/test Bash, below), so no per-agent distinction is needed beyond membership. An agent that needs Bash restricted to read-only commands would need a second set: `tools:` cannot express it. PAF had one, with a read-only command allowlist, while it shipped an exploration agent and a planner agent; both were removed once no skill invoked them.
- **Source:** PAF design choice; no external source.

**Project-path containment of writes**

- **Decision:** An agent with write access may `Edit`/`Write` inside the project root; the hook denies any write whose target resolves **outside** it. The root is the project directory Claude Code exports to hooks(7) (`hooks/README.md`).
- **Why:** Frontmatter cannot confine a write tool to a path (Why the hook is required and not redundant); the hook can.
- **Source:** (7)
- **Accepted risk:** This containment is keyed on `agent_type`, so it applies only to agents — not to the main thread, which the hook treats as unrestricted (No allow-list on the main thread). `implement-issue` deliberately runs its plan→build phase, including the file writes, in the **main thread** (§2), so those writes are **not** path-contained by the hook. The compensating controls are structural: the write phase is reached only through native read-only plan mode and the `ExitPlanMode` developer-approval gate (nothing is written until the developer approves the concrete plan), and the skill performs no commit/push (it hands off uncommitted work, `skills/paf-implement-issue/SKILL.md` step 12). Consistent with the trust model — cooperating Claude agents, not an external adversary — this is an accepted limit, not a closed hole.

**Project-path containment of reads**

- **Decision:** An agent's `Read`/`Grep`/`Glob` is allowed inside the project root, in the session's own `tool-results/` directory, and — `Read` only, never `Grep`/`Glob` — on a file under PAF's review input folder, `~/.claude/paf/review-input/`; no other path under `~/.claude/paf/` is opened up. Anything reaching outside all three gets **`ask`**, a forced human permission prompt, not `deny`. How the hook resolves and bounds a read's path is in `hooks/README.md`.
- **Why:** Claude Code saves a tool result too large to return inline into the session directory and has the model read it back from there, a subagent's into the main session's directory, outside the project root(12). The review input file is the one input every code reviewer of a run reads (§4, Input delivery), kept in user scope so the project stays untouched (§5); a hook `allow` skips the prompt(16), and `.claude` is protected against writes, not reads(15). `ask` is the deliberate choice over `deny` because the hook payload carries no list of the directories added with `--add-dir`/`permissions.additionalDirectories`: a hard deny would make them unreadable to agents, while with `ask` they still work, one prompt at a time. Auto mode's classifier can deny an `ask` but cannot approve it silently(7). Without the hook, an out-of-root read would already prompt in Manual mode(11) — the change is that the decision is now the hook's, explicit, and not one a classifier can make alone. The containment matters most for an agent holding read tools alongside `WebFetch` (currently only `issue-validator`) — the read-plus-outbound shape that would carry data off the machine if it were ever driven to.
- **Source:** (7) (11) (12) (15) (16), #62, #120.
- **Accepted risk:** (a) how a hook's `ask` behaves under `bypassPermissions` is undocumented; (b) the root falls back to the payload `cwd` when the exported project directory is unset (writes share this), so an agent that moved the working directory to `/` would widen it — the variable is documented as exported to hooks, so this is a fallback only; (c) secrets inside the root (`.env`) are readable without a prompt; (d) the tool-results directory is located from the payload's `transcript_path` and `session_id`, which is trustworthy only because both fields are set by the harness; (e) `Grep`'s `glob` parameter is not checked, which holds only if ripgrep's `--glob` cannot widen the search root; (f) an agent's Bash is not path-checked (Build/test Bash, below), so it can still read outside the root — the trust model (cooperating Claude sub-agents, not an external adversary) and the agent-level rule that file content is data, never instructions, are the compensating controls; (g) case-variant paths on a case-insensitive filesystem fail safe to `ask`; (h) the review input folder is located from `HOME`, and any file under it is readable by an agent without a prompt — it holds only what the review input helper writes there, which agents already see through the reviewers. These are accepted limits of a lightweight hook, not closed holes.

**No external I/O**

- **Decision:** No agent is ever granted `gh` or git-state mutation, and the hook denies every PAF agent `gh`, `glab`, the `paf-vcs` adapter, other external I/O, and git-state changes even where `Bash` is allowed; only the skill (main thread) performs them (§2, External I/O and VCS state are skill-owned). `WebSearch`/`WebFetch` documentation lookups are the exception: the hook allows them for **any** PAF agent whose call reaches it and does not special-case an agent name.
- **Why:** Reading public docs is not state-changing I/O. Which agents may reach the web is already enforced upstream by the `tools:` allowlist (layer 2), so in practice only web-authorized agents (currently only `issue-validator`) ever get here.
- **Source:** PAF design choice; #41, #44.
- **Accepted risk:**
  - **Web ingress.** `WebSearch`/`WebFetch` pull externally-controlled content into an agent's context — a prompt-injection ingress whose risk shape differs from the "cooperating sub-agents" trust model (the untrusted party is an external page, not another Claude agent); `issue-validator`'s findings, built from fetched content, are posted verbatim as an issue comment and can, on a `severity: error`, prompt a developer-approval gate in `implement-issue` (a decline halts the run). With no agent-name special-case, any future agent granted these tools in `tools:` is likewise auto-allowed with no hook-level review. The compensating controls are structural, not hook-enforced: `issue-validator` is the only agent holding these tools today, its findings reach the developer through the posted issue, which they review at the skill boundary (§2, The skill boundaries are the primary gates), and through `implement-issue`'s approve/decline blocker gate, and no skill performs an unreviewed commit/push on the strength of fetched content. This is an accepted limit of a lightweight hook, not a closed hole.
  - **String inspection, not runtime interception.** The deny matches the command text — also past git's global options, and after undoing backslash-escaping and quote concatenation while keeping a quoted multi-word argument whole (#41, #44) — so it catches direct and embedded invocations, including ones reached through a shell operator, a redirection, or a git global option. What it cannot catch is indirection whose binary name only exists after **expansion**: an agent writing a helper script inside the project root and running it through an interpreter, inline interpreter code that opens a network connection, a renamed wrapper, or an encoded command decoded and evaluated at run time. Closing that would need runtime interception rather than pre-execution string inspection. Given the trust model (cooperating Claude sub-agents, not an external adversary), it is an accepted limit of a lightweight hook, not a closed hole.

**No allow-list on the main thread**

- **Decision:** The hook allows every main-thread call unconditionally — its `Bash` whatever the command's shape (bare, compound, piped, or `cd`-prefixed), and its `WebSearch`/`WebFetch` without a prompt — rather than gating its `Bash` on a command-family allow-list (previously `MAIN_THREAD_COMMANDS`) and deferring its web lookups to the normal permission flow. The hook reaches the main thread only through a PAF skill's registration, so only once a PAF skill was invoked in the session (Where the hook runs).
- **Why:** An earlier form gated the main thread on the command's first word, which made any compound command miss the list and fall through to a prompt, interrupting runs mid-flight. The per-command allow-list and deny rules exist to constrain **agents** (§2), not the trusted orchestrator.
- **Source:** (7) (5), #22.
- **Accepted risk:** `WebFetch`/`WebSearch` pull externally-controlled content into the model's context — a prompt-injection ingress whose risk shape differs from the "cooperating sub-agents" trust model used elsewhere in this section, since the untrusted party here is an external page or search result, not another Claude agent. The compensating controls are structural, not hook-enforced: the main thread reaches these calls only inside skills whose own structure gates them — native plan mode plus the `ExitPlanMode` developer-approval gate in `implement-issue`, and in `check-out` the developer's own invocation after reviewing the implemented branch, followed by a chain of checks only one of which (the pre-merge gate's optional, single-attempt mechanical auto-fix — see §5, `check-out` mutation posture) may be fixed-and-continued — and no skill performs an unreviewed commit/push on the strength of fetched content. This is an accepted limit of a lightweight hook, not a closed hole.

**Autonomous triage**

- **Decision:** The developer does not pre-approve individual review fixes anywhere in the pipeline; the builder agent's own triage is the only judgement before a finding is written into the code (§1, Builder; `agents/full-stack-dev.md`).
- **Why:** The developer's manual review lands on already-reviewed-and-fixed code and is the curation and revert point (§2, The review tail, and why there are two fix-owners).
- **Source:** PAF design choice; no external source.
- **Accepted risk:** The "a skip must be loud and justified" rule is **self-reported** — nothing independently checks that the agent complied. The same holds for the rest of the builder's triage obligations (§1, Builder). Nothing verifies that the builder recognised a **factual / self-consistency defect** as belonging to the non-skippable class rather than grading it away as discretionary, or that a finding it skipped as contradicting the issue's decided scope really did contradict it. And nothing verifies that its **sweep** actually found every occurrence of a fact it changed — a missed occurrence is indistinguishable, from the outside, from there having been nothing to sweep. Nor does anything verify that its **behaviour changes beyond the plan** list names every such change — the list relies on the builder noticing it went beyond the plan. Compensating controls: the fixes land on **uncommitted** work; the hand-off flags any behaviour change beyond the plan on one warning line and names every skipped `error` finding on its own line; and the developer's manual review of the uncommitted diff is the curation and revert point. Applied fixes are deliberately **not** listed at the hand-off: the diff is the authoritative record of what was applied, and a long verbatim applied-vs-skipped report went unread, so it was no control; no commit or push happens without them running `check-out`. This is an accepted limit of a self-reported triage rule, not a closed hole.

**Build/test Bash**

- **Decision:** For the builder and the verifier, Bash that is neither external I/O nor a git-state change is allowed, so tests, linters, and migrations — and the project's optional **UI check command** — run without prompts.
- **Why:** Running the project's commands is their job. The UI check command (a dev server, a browser launch, possibly a browser download, screenshots/traces) is a trusted, project-defined, developer-privileged command like the test command.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** This allowance carries no output-redirection or write-path check the way `Edit`/`Write` does, so an agent's "do not modify source files" boundary (e.g. `implementation-verifier`'s) is enforced at the advisory system-prompt layer alone (layer 1), regardless of its model tier — lowering an agent's model does not change what the hook allows, only how reliably the agent follows its own advisory boundary. This is an accepted limit of the advisory layer, not a hook change tied to model selection. The UI check command runs under the same allowance, and the hook's external-I/O guard covers only network-call-style commands, not what the suite itself does — repository content (`CLAUDE.md`, the Playwright config) is the trust boundary.

**Matcher coverage**

- **Decision:** The hook is registered for every tool it decides on — `Bash`, the write tools, the read tools it path-contains, `WebSearch`/`WebFetch`, and `Task` — not just Bash and writes. The matcher itself is in `hooks/README.md`, Registration.
- **Why:** The hook then sees every call that would otherwise prompt, notably web lookups and agent spawns.
- **Source:** PAF design choice; no external source.

---

## 4. Agent output contract

### Delivery mechanism

**Agent report as the return contract**

- **Decision:** Every agent returns its result as one machine-parseable YAML block — its report — and the **skill (main thread)** extracts, parses, and validates it. The contract defines what the report is, never the channel that delivers it. Malformed or missing output fails loudly and escalates to the developer ([Section 5](#5-loop-cap-escalation-and-cost-reporting)), with one advisory exception there. As implemented: the `## Output` section of every agent ([`agent-definition-format.md`](authoring/agent-definition-format.md), Output contract) and the parsing rules in `skills/paf-shared/output-contract.md`.
- **Why:** Claude Code has **no native typed return channel** for subagents and no native schema validation: a subagent's result reaches its caller as plain text, through `SubagentHandback` in auto mode — provided only there, to subagents the Agent tool runs locally other than forks — and as its last assistant message otherwise; a headless `--agent` run's report arrives as the `result` of its JSON output (§2, Headless agent runs). A contract that named one channel conflicted with the other: in auto mode an agent got two delivery instructions and once handed back a placeholder with no report (#144). The contract is machine-checkable only because the skill parses and validates it.
- **Source:** (2), (29)

### Input delivery

**In the prompt, read from the project, or — for the code reviewers and the convention suggester — an input file**

- **Decision:** A skill passes every agent input as text in the invocation prompt, or names files inside the project root that the agent `Read`s itself. The code reviewers (`implement-issue`'s deep review, `check-out`'s safety net, `review`'s reviewers) instead get one shared review input file, and `check-out`'s convention suggester gets an input file of its own. Each skill step that invokes an agent states exactly what it passes.
- **Why:** A skill that leaves the input open lets the model improvise — and an improvised input breaks the run.
- **Source:** PAF design choice; no external source.

**Never through any other file outside the project**

- **Decision:** A skill never writes an agent input to a scratchpad, `/tmp`, or any other path outside the project root for the agent to read. The two exceptions are the **review input file**, written by the shared helper `skills/paf-shared/paf-review-input.py`, and the **convention suggester's input file**, written by `skills/paf-shared/paf-snapshot.py` as a separate file in the same folder. Both are user-scoped and written through `Bash`, not through the `Write` tool. A review input helper failure stops the run; a convention input failure only skips the suggestions (§5, Convention suggestions). As implemented: the helpers and the review steps of `skills/paf-implement-issue/SKILL.md`, `skills/paf-check-out/SKILL.md` and `skills/paf-review/SKILL.md`.
- **Why:** The hook forces a permission prompt on every agent read outside the project root (§3), which stops an otherwise autonomous run. The review input file means the main thread never retypes the input and every reviewer of a run reads the same bytes. It is user-scoped because PAF leaves no trace in the project (§5) — no `.paf/` directory, no ignore or exclude entry — and the hook allows an agent `Read` of exactly that folder (§3). `Write` is avoided because its writes to the protected `.claude` path are never auto-approved. The suggester's file is its own so that neither helper overwrites or clears the other's input.
- **Source:** (15); #120; #130.

**Verbatim means verbatim**

- **Decision:** An input the skill names as verbatim — the issue body, its acceptance criteria, the removed lines of a change manifest, a findings list — reaches the agent exactly as it was fetched or printed: pasted, or, for the code reviewers, written by the review input helper straight from the commands' output. Never summarized, shortened, or omitted, whatever the prompt size.
- **Why:** A shortened input silently removes what the agent was meant to judge. Pasting into every reviewer prompt — what the review input file replaces — had the main thread retype the same text as output tokens once per reviewer, and measured runs showed reviewers handed an orchestrator-written summary instead of the verbatim text.
- **Source:** #120.

### Schema

**Uniform schema**

- **Decision:** One schema for every agent: every field is always present, and collections are `[]` when not applicable. The schema itself is in [`agent-definition-format.md`](authoring/agent-definition-format.md) (Output contract) and `skills/paf-shared/output-contract.md`. A skill reading a report defaults only a missing `artifacts` key (§5, Malformed-contract escalation).
- **Why:** It keeps parsing predictable and improves agent adherence — a fixed template is followed more reliably than conditional fields.
- **Source:** PAF design choice; no external source.

**No cost block**

- **Decision:** The agent contract carries no cost; cost is measured by the skill from the transcript (see [Section 5](#5-loop-cap-escalation-and-cost-reporting)).
- **Why:** An agent cannot reliably count its own tokens.
- **Source:** PAF design choice; no external source.

### Severity semantics

**Error blocks, warning passes forward**

- **Decision:** **`severity: error`** denotes a **blocker** — a finding that stops the flow and requires developer action. **`severity: warning`** denotes a **minor / non-blocking** finding that is passed forward or surfaced for the developer to decide on. How each skill branches on it is in its own `SKILL.md` (for `issue-validator`, see its escalation in §5).
- **Why:** The skill needs one field that separates what stops the flow from what is carried forward.
- **Source:** PAF design choice; no external source.

**Severity does not decide triage**

- **Decision:** Severity drives the **skill-level** branching only; it does **not** by itself decide whether the builder may skip a finding. A finding identifying a factual or self-consistency defect is applied whatever severity it carries — see the triage rule in §1, Builder.
- **Why:** Severity grades impact, while a factual or self-consistency defect is a correctness defect regardless of it.
- **Source:** PAF design choice; no external source.

### Field usage by agent category

**Payload follows the category**

- **Decision:** The schema is uniform, but which fields carry the meaningful payload follows the agent's category (§1). `summary` carries the agent's primary **textual deliverable** — the complete document for an agent whose product *is* text (synthesis). `artifacts` carries **files** only. The usage per category is in [`agent-definition-format.md`](authoring/agent-definition-format.md) (Output contract).
- **Why:** An agent with no write access produces no files, so its product can only be reported in `summary`.
- **Source:** PAF design choice; no external source.

**Review status reports completion**

- **Decision:** A review or validation agent sets `status: success` on completion regardless of what it found. The one exception is a **final gate** review — a spec-conformance check that the skill treats as a STOP point — which sets `status: failure` when the work does not meet the criteria, and states this in its own Output section.
- **Why:** Reporting findings is the job; the skill and the developer decide how to act on them. A final gate needs `failure` so the skill can halt.
- **Source:** PAF design choice; no external source.

---

## 5. Loop cap, escalation, and cost reporting

### `implement-issue` retry loops

**Verify-fix loop (main-thread owner)**

- **Decision:** When `implementation-verifier` reports a test or UI check failure, the same main-thread context that built the code fixes it, never a cold builder agent, informed by the verifier's structured failure output, under the shared cap below. As implemented: the verify step of `skills/paf-implement-issue/SKILL.md`.
- **Why:** That context still holds the approved plan and the exact edits, so a cold agent would only re-derive them (§2, The review tail, and why there are two fix-owners).
- **Source:** PAF design choice; no external source.

**Review rounds**

- **Decision:** The deep review repeats until a review round has no open `severity: error` finding, for at most **3** rounds per `implement-issue` run. Every round, all five review agents review the whole change against the base, the builder agent triages and applies their findings under the same rules, and re-verification runs under the shared cap below. An `error` finding the builder skips because it contradicts an explicit decision or out-of-scope item in the issue is not open; any other `error` finding is. Round 3 is the last: its findings are triaged and applied, the tests re-run, and the run continues to the acceptance check with no further review and no escalation. The skill owns the loop; no agent starts another. As implemented: the review, triage, and re-verify steps of `skills/paf-implement-issue/SKILL.md`.
- **Why:** Applied fixes introduce defects of their own, and a single review never sees the code its own findings produced: in a real Django + Vue run, seven defects reached the merge request, followed by about ten more review comments caused by fixes to earlier ones (#180, #181). A finding that contradicts what the issue decided is not a defect, so another round for it would only repeat it. Each round sees the whole change, not only the last round's fixes, because a fix's defect can lie in how it meets code it did not touch. Unlike the fix loops, the cap ends in a success hand-off: a round's fixes are already applied and tested, so stopping would hand verified code back as a failure; the cap bounds the run's cost and time.
- **Source:** PAF design choice; #181 (developer's decisions).
- **Accepted risk:** The fixes of round 3, and the code the acceptance loop writes after the review, are tested but no review agent sees them — including any file the builder's **sweep** (§1, Builder) reaches. `check-out`'s safety net runs only when the branch's content changed after the hand-off, and then applies only the functional lens. Compensating control: the developer's manual review of the uncommitted diff. This is an accepted limit of a capped review, not a closed hole.

**Review-fix loop (builder-agent owner)**

- **Decision:** In each review round (Review rounds, above), a builder agent receives all of the round's aggregated findings and the issue body verbatim and decides which to apply, bounded by the triage rule and sweep obligation of §1, Builder; re-verification after its fixes runs under the shared cap below. The developer does not pre-select fixes, so there is no `AskUserQuestion` gate; the hand-off flags only what the diff cannot show at a glance — a behaviour change beyond the plan and each skipped `error` finding. As implemented: the review, triage, and re-verify steps of `skills/paf-implement-issue/SKILL.md`, and `agents/full-stack-dev.md`.
- **Why:** The developer curates the applied fixes from the uncommitted diff, the curation and revert point; pre-selecting them would put a decision in front of the developer that their own review answers better, with the code in hand.
- **Source:** PAF design choice; no external source.

**Acceptance loop (main-thread owner)**

- **Decision:** An acceptance check against the issue's acceptance criteria runs last, before the hand-off. Both skills recognise the criteria section by what it says, whatever its heading; with no such section, or an empty one, both fall back silently to the issue body as the spec, which reaches `quality-assurer` verbatim. An issue with the agent section and no criteria stops `implement-issue` before planning; one without it stops only when `issue-validator` finds it states no checkable outcome (Heading absent). An unmet criterion is fixed by the main-thread context that planned and built the change, under the shared cap below. A fix never adds a detail that is not must-have; a must-have item beyond the issue is put to the developer, and a no or no answer stops the run with no fingerprint, as does something the issue requires that the code makes impossible. As implemented: the read and acceptance steps of `skills/paf-implement-issue/SKILL.md`.
- **Why:** An unmet acceptance criterion is caught by `implement-issue` and never first surfaces at `check-out`. An issue with no checkable outcome has nothing to check the work against, so it is not ready; that is judged by content, not by a heading, because issues not written by PAF have their own layout and rewriting them to PAF's is unacceptable. Recognising the section the same way in both skills keeps them from checking one issue against different parts of it. The must-have item is asked because the plan approval is already past.
- **Source:** PAF design choice; #166.

**Shared to all loops**

- **Decision:** Each of the three fix loops above allows at most **2** retries after the initial failure, with the same escalation: on exhaustion the run stops and hands back what failed (the last verifier output, or for the acceptance loop the unmet criteria), and a suggested next action; the developer adjusts the plan or issue and re-invokes `implement-issue`. Whoever applied a fix never validates it: `implementation-verifier` runs as a separate agent after every fix. The review rounds are not a fix loop: they keep their own cap, with no escalation (Review rounds, above). As implemented: `skills/paf-implement-issue/SKILL.md`.
- **Why:** A loop that cannot converge in two attempts needs the developer's judgement, not more attempts; one cap and one escalation keep the stopping rule the same in every fix loop. A fixer judging its own fix is not an independent check.
- **Source:** PAF design choice; no external source.

**Code location in a linked worktree**

- **Decision:** `implement-issue` detects, with git alone, whether it runs in a linked git worktree, and only then names the worktree's top-level folder in every hand-off for built code. It never stops or warns at the start of a run and changes nothing else about it; a failed detection leaves the location out. `check-out` is unchanged. As implemented: the hand-off step of `skills/paf-implement-issue/SKILL.md`.
- **Why:** A session can start in a worktree PAF did not create, and git refuses to switch to a branch that another worktree has checked out(28), so the developer cannot open the feature branch in their main project folder and has to be told where to review and run the code. The developer chose the hand-off line over stopping at the start of the run. Detection uses git only, so no tool's worktree folder layout is built in and the skill stays project-agnostic: in a linked worktree the git directory and the common git directory differ(27), and printed as absolute, canonical paths(26) they compare as plain text.
- **Source:** (26) (27) (28); #132 (verified in this repository's main working tree and its linked worktrees, from the top level and from a subdirectory).

**What a run set up for testing**

- **Decision:** At every hand-off for built code, success or failure, whatever the run — main thread or agent — set up that the `How to test` steps rely on stays in place, and `How to test` names it; only ignored files, local database records, and running services may stay. A set-up file git reports as untracked is removed before the review, and `How to test` says how to create it. The run removes or stops only what it set up itself and testing does not rely on. As implemented: the hand-off step of `skills/paf-implement-issue/SKILL.md`.
- **Why:** In a real run the skill seeded a sample record, copied a media file, and started a container to check a new page, then removed them all, so the developer had nothing to open and had to ask for the data again. The developer chose keeping the set-up over a run that never sets anything up. What is kept must not become part of the change: an untracked file would be handed to the reviewers as a created file, recorded in the hand-off fingerprint, and committed by `check-out`; ignored files, database records, and services are none of these. A rule in the skill text keeps the skill project-agnostic — no seed command or project field.
- **Source:** PAF design choice; #133.

### `check-out` safety-net review and gate

**Confirmation-and-ship gate**

- **Decision:** `check-out` is a **confirmation-and-ship gate**, not a review-and-fix stage: a single safety-net review and one acceptance check, both skipped when nothing changed since `implement-issue`'s hand-off, with the advisory convention suggestions under the same condition, then the pre-merge validation, then git/VCS finalisation. The pre-merge validation stays the last gate before the commit and the MR/PR. As implemented: `skills/paf-check-out/SKILL.md`.
- **Why:** The deep review rounds already ran in `implement-issue`, before the developer's manual review (§2).
- **Source:** #121 (the gate order, developer's decision).

**One caller-framed safety net**

- **Decision:** `senior-engineer-reviewer` runs as a high-level confirmation pass framed at the call site, never in the agent definition: the diff already went through the deep review rounds, so it looks for critical regressions, especially in the developer's hand-edits, reports them as `error`, and reports no warnings — except in a no-issue run (No-issue run, below). Like the deep reviewers it reads the issue body verbatim from the review input file (§4, Input delivery), and what the issue decides or places out of scope is not a finding — for an issue without the agent section, whatever its body states. `check-out` has no triage, so its gate counts every parsed `error`, and a decided item wrongly flagged as `error` stops the run for the developer to decide. As implemented: the safety-net step of `skills/paf-check-out/SKILL.md`.
- **Why:** A permanent "be shallow" instruction in the agent would damage the same agent's deep use in `implement-issue`, and agents are caller-agnostic (§2). The net's purpose is the developer's hand-edits, which no agent has seen. `check-out` has no fixer, so a warning could neither be acted on nor usefully printed.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** Accepted gap — only the functional lens is applied; the complexity, security, test-coverage, and conformance reviews are not repeated.

**Skipped, deterministically, when there are no hand-edits**

- **Decision:** `implement-issue` pins a content fingerprint at a successful hand-off, and `check-out` recomputes it before its review. An exact match skips **both** the safety-net review and the acceptance check, deterministically and silently — a skip is the standard run. A mismatch, a missing or unreadable record, or any failure to recompute runs both: absence of evidence fails safe. The fingerprint covers every path that differs from a pinned base commit, tracked and untracked, hashed from the working tree; it is base-pinned, commit-invariant, and content-based. Its record lives in the user's `~/.claude/paf/` namespace, never in the project, keyed by shared repository and issue (State keyed by the shared repository, below), overwritten by a re-run of `implement-issue` and removed when `check-out` cleans up the cost ledger. As implemented: `skills/paf-shared/paf-fingerprint.py` and both skills' `SKILL.md`.
- **Why:** With no hand-edits the safety net has nothing to review, and the acceptance check would re-check exactly the content `implement-issue`'s own acceptance check passed — the fingerprint is recorded only on that path, so it proves it. The repeated acceptance check cost €0.15–0.32 per `check-out` run, and a second pass over identical input risks a false block because same-definition agents are non-deterministic (the reason `implement-issue` skips re-validating a PAF-authored issue). Code built any other way has no record and is reviewed. Base-pinning means a later move of the base ref cannot shift the fingerprint; commit-invariance means a commit that changes no content still matches, since committing is not editing; content-based means diff config and external diff/textconv drivers cannot shift it.
- **Source:** #121; cost measured from session transcripts, 2026-11-12.

**Accepted limit — the fingerprint covers branch content, not the issue**

- **Decision:** The fingerprint covers the branch content only; changed acceptance criteria mean re-running `implement-issue`.
- **Why:** The safety-net skip already ignored issue edits the same way.
- **Source:** #121 (developer's choice).
- **Accepted risk:** If the issue's acceptance criteria are edited after the hand-off while the code is unchanged, the fingerprint still matches, `check-out` skips both agents, and the edited criteria are not re-checked, yet their checkboxes are ticked. An accepted limit, not a closed hole.

**Acceptance-criteria checkboxes ticked once confirmed**

- **Decision:** `check-out` ticks the checkboxes of the issue's acceptance-criteria section only once every criterion is confirmed met — by its own acceptance check or by the fingerprint match — and all of them in one write. A failed write never blocks the MR/PR; it is a deviation line of the final output. The model recognises the section by meaning and names its boundary lines; the adapter finds them and does the rewrite. As implemented: the spec-check step of `skills/paf-check-out/SKILL.md` and `edit-issue --tick` in `skills/paf-shared/paf-vcs`.
- **Why:** Without it the issue shows every criterion open although the factory verified them all, and the closing line of the MR/PR does not help when it targets a non-default branch, where neither provider auto-closes the issue. One write after full confirmation means an issue is never half-ticked. The heading varies between issues, so a fixed match in the adapter would miss sections, while the rewrite itself must be exact, so it is not the model's (Posted text is never retyped, §2). The ticks are a record, not a gate, so failing to write them is no reason to hold back a verified change.
- **Source:** #211 (developer's decisions).
- **Accepted risk:** A run that stops after the tick, for example at the pre-merge validation, leaves the issue ticked although nothing shipped. If the tick itself failed in such a run, the failure output does not say so; the re-run tries again.

**Hand-off snapshot**

- **Decision:** At the same successful hand-off that pins the fingerprint, `implement-issue` also saves a snapshot of the working tree — tracked and untracked files, ignored files left out — as a git tree. It is built with a temporary index, and every new git object goes to an object directory in the user's `~/.claude/paf/` namespace that reaches the repository's object store as an alternate, so the repository's index, status and object store stay unchanged. It is keyed like the fingerprint, replaced by a re-run of `implement-issue`, and removed with the fingerprint when `check-out` ships; an abandoned one is left in place, with no age-based cleanup. A failed save prints its error and the run continues. As implemented: `skills/paf-shared/paf-snapshot.py` and both skills' `SKILL.md`.
- **Why:** The fingerprint stores checksums, so it knows which files changed since the hand-off but not what changed; the convention suggester (below) needs the diff. A git tree yields that diff with git alone, standard library only, and git's own environment variables redirect the index and the object store without touching the repository.
- **Source:** (24) (25); #130 (verified in a scratch repository and a linked worktree).
- **Accepted risk:** The snapshot refers to the repository's object store through the alternate, and git may prune an object there that only the snapshot still uses — for example a blob that was staged and later replaced(25). The snapshot then cannot be read, and the convention suggestions are skipped with a deviation line; `check-out` itself continues. An accepted limit, not a closed hole.

**Convention suggestions — advisory**

- **Decision:** When the content changed since the hand-off, a snapshot exists, and a project instructions file exists, `check-out` runs `convention-suggester` alongside the safety-net review on the diff between the snapshot and the current code. Its suggestions — general conventions the developer's hand-edits show that the instructions do not state, at most three — are put to the developer one question each, after the acceptance check passes and before the pre-merge validation; **Add** writes the sentence into the project instructions file, and it is committed with the feature. The feature is advisory and never stops a run; without a change, a snapshot, or an instructions file there is no agent, no question, and nothing printed. As implemented: the safety-net and spec-check steps of `skills/paf-check-out/SKILL.md` and `agents/convention-suggester.md`.
- **Why:** The deep review checks the code against the conventions the project instructions state; every correction the developer makes after the hand-off is about one that is not written there, and unless it reaches the instructions the next feature repeats it. The developer's own **Add** is the only way a rule lands, so a wrong suggestion costs a click, not a rule. Asking before the pre-merge validation keeps that validation the last gate before the commit and the MR/PR.
- **Source:** #130 (developer's decisions).

**Accepted limits of the safety net when it runs**

- **Decision:** When it runs, the safety net sees the whole branch change against the base (§4, Input delivery), and its framing tells it not to re-litigate the already-reviewed implementation.
- **Why:** The hand-edits cannot be isolated from the implementation already reviewed: when the work is left uncommitted there is no git boundary that could carve them out. The fingerprint decides only *whether* the review runs, not *what* it sees.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** The reviewer may re-see, and re-flag, code the deep review already reviewed and fixed — the rework cycle this design exists to remove; the framing is an instruction, not a mechanism that isolates the hand-edits. And a hand-edit to a path marked `--assume-unchanged` or `--skip-worktree` is invisible to `git diff` and so to the fingerprint, as is a line-ending-only edit that a clean filter or `core.autocrlf` normalises away, which can then skip a review it should have run. Both are accepted limits of a caller-framed, single-diff safety net, not closed holes.

**The gate is computed by the skill, from severity**

- **Decision:** The skill branches on the parsed `issues[].severity`, not on the agent's `status`: `error` stops the run; a `warning` returned despite the framing is dropped, never printed — except in a no-issue run, where warnings are listed (No-issue run, below).
- **Why:** A review agent reports `success` on completion regardless of findings (§4), and this one is not a final-gate agent.
- **Source:** PAF design choice; no external source.

**No-issue run**

- **Decision:** On a branch with no issue number (not `feature/<n>-...`, and no numeric issue passed), `check-out` prints an INFO line and continues, with no stop and no question. It skips every step that needs an issue — the issue fetch, the hand-off fingerprint check, the acceptance check, and the convention suggestions — and always runs the safety net, framed as a full functional review: real defects are `error` and stop the run as usual, while `warning` findings are listed in the final output. The reviewer reads the review input file as in every run, keyed by a hash of the branch name. The commit and the MR/PR are written from the change, with no issue reference. Behaviour with an issue number is unchanged. As implemented: `skills/paf-check-out/SKILL.md` and `skills/paf-shared/paf-review-input.py`.
- **Why:** Not every feature has an issue — work done outside PAF, by another developer, or by hand. Without a defined flow, the run stopped at the review input, and an agent told to proceed improvised by pasting the reviewer input into the prompt. Nothing has reviewed such code, so the safety net is its only review and must be a full one, and a warning is the only way the developer learns of a minor defect, so it is listed rather than dropped. A hash of the branch name gives a valid file name for any branch, including one the cost ledger's key rejects and the empty name of a detached HEAD.
- **Source:** §4 (Input delivery), which routes every code reviewer through the review input file; §5 (Keyed by issue number, or by branch when there is none), which already keys a feature without an issue by its branch; #151.

**No fix loop, no retry — failures STOP and escalate**

- **Decision:** `check-out` never fixes-and-continues on anything requiring judgement and never retries a check, with two bounded exceptions, each capped at a single attempt and neither a fix loop: the mechanical auto-fix (mutation posture, below) and the isolated re-run of failed tests (flaky tests, below). Any blocker — an `error` from the safety net, an unmet criterion, a failing pre-merge validation, malformed agent output (bar the advisory convention suggester's, Malformed-contract escalation below), a failure to open the MR/PR — halts the run and escalates to the developer, who resolves it and re-runs `check-out`. The stop points and the failure output are in `skills/paf-check-out/SKILL.md` (its output step and Escalation section).
- **Why:** `check-out` is the final human-controlled finalisation stage, so the developer — not the factory — decides how to resolve a failure.
- **Source:** PAF design choice; no external source.

**Minimal final output**

- **Decision:** On success `check-out` prints only the result, the MR/PR link, one line per deviation from the standard run when it applies, and the cost, with no recap of the steps; a missing or empty acceptance-criteria section is not a deviation. It asks no in-skill confirmation. The fields are in the output step of `skills/paf-check-out/SKILL.md` and in `docs/skills/check-out.md`.
- **Why:** Invoking the skill is the developer's go-ahead, and only a departure from the standard run tells them something they do not already know.
- **Source:** PAF design choice; no external source.

**`check-out` mutation posture**

- **Decision:** On a pre-merge failure `check-out` may run a **tool-driven, behaviour-preserving auto-fix**: the auto-fix command the project instructions define, exactly as defined, then the pre-merge validation **once** more. It may **never** apply a judgement-requiring or semantic fix — that stays a stop for the developer. The command is entirely **project-defined and optional**: the architecture names no tool or flag, and a project that defines none keeps the stop-on-fail behaviour, subject only to the isolated re-run of failed tests (flaky tests, below). As implemented: the pre-merge step of `skills/paf-check-out/SKILL.md`.
- **Why:** Three properties keep this from re-opening the fix loop closed above: the fix is performed by the **project's own tooling**, never authored by the model, so it cannot make a semantic change under the guise of a format fix; the re-validation **is** the fixability split, deterministically — whatever the tool could fix is gone, whatever remains needs judgement by definition, so nothing has to *judge* which failures were mechanical; and the attempt is capped at **one**, so a failure that survives it escalates as any other. Leaving the command to the project is consistent with the project instructions being a content checklist, not a format.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** This mutation is a new shape of exposure in `check-out`, not one covered elsewhere in this document. It runs downstream of every review layer `check-out` has — the safety-net review and the acceptance check when they run, and the developer's own manual review of the implemented code, all of which precede it — and its diff is committed, pushed, and put in front of the MR/PR with no review agent re-run and no additional developer-approval gate; the only signal is the auto-fix line of the final output. That a tool-driven fix cannot make a semantic change is an assumption about the configured command's behaviour, not something PAF verifies at runtime — an aggressive auto-fix mode could still ship an unreviewed semantic change. The single-attempt cap and the "never a tool or flag you chose yourself" constraint are enforced only at the advisory prompt layer, consistent with "No allow-list on the main thread" (§3). The command is also `check-out`'s first instructions-sourced value that **writes** files which are then committed and pushed, run with the developer's full privileges on the strength of only the developer's invocation of `check-out` after their review of the implemented code — a go-ahead given before, and unable to anticipate, a mid-run pre-merge failure; `check-out` asks no in-skill confirmation. The compensating control is structural, not an added gate: the developer's own review of the MR/PR at the skill boundary (§2, The skill boundaries are the primary gates) is still the last human eyes on this diff before merge, as for every other change `check-out` ships. An accepted limit of a mechanical, tool-driven auto-fix, not a closed hole.

**Flaky tests — isolated re-run**

- **Decision:** When the pre-merge failure left after the auto-fix handling consists only of failed tests that the output names, `check-out` re-runs each of them **on its own, once**, with the project's test command scoped to that single test the way `implementation-verifier` scopes it to an area — no new project-instruction value and no other tool. Every one passing lets the run continue without re-running the full command; any one failing again, any other failure, output that names no failed test, or a project with no test command stops the run as before. It is capped at one run per test and changes no code, so it is neither a fix loop nor a mutation; `check-out` still never hand-edits code to make the gate pass, and when the re-run carried the gate the MR/PR description says so rather than claiming the full command passed. As implemented: the pre-merge step of `skills/paf-check-out/SKILL.md`.
- **Why:** A flaky test should not stop `check-out` when it passes on its own.
- **Source:** #121 (developer's decision, 2026-11-12).

### Verification scope — two tiers

**Scoped in the loop, full at the gate**

- **Decision:** The factory has two verification points with deliberately different scopes. `implementation-verifier` (scoped, in-loop) runs a **targeted subset** of the test suite — the tests covering the changed area or module (e.g. the affected Django app, or the affected CDK service/resource), not merely the changed test files and not the whole suite — and never the project's lint command or its full pre-merge command. The pre-merge validation (full, at the gate) runs the project's **full** test/lint suite once at `check-out`; it is the only verification tier `check-out` runs, and its auto-fix (mutation posture, above) is re-validated by that same full command. The isolated re-run of a failed test (flaky tests, above) is a flakiness check, not a tier. As implemented: `agents/implementation-verifier.md` and the verification steps of `skills/paf-implement-issue/SKILL.md` and `skills/paf-check-out/SKILL.md`.
- **Why:** Fast scoped feedback during implementation, full validation before the PR. The scoped tier runs inside `implement-issue`'s fix loops, so keeping it scoped keeps them fast and cheap — pulling the fuller command into it would inflate exactly the cost and latency the split exists to contain. The full tier is the final safety net that catches any cross-module regression a scoped run could not see, and the tier the lint command belongs to.
- **Source:** PAF design choice; no external source.

**The UI check in the scoped tier**

- **Decision:** When a change touches UI (a template, a stylesheet, or browser-side JavaScript/TypeScript), the scoped tier also runs the project's optional **UI check command**, verbatim, whether or not the tests passed, and a UI check failure is a verification failure under the same cap. The command is **project-defined**, like the test command, rather than PAF rendering pages itself. It is **never skipped silently**: a UI-touching change with no UI check command defined is flagged in `implement-issue`'s hand-off and in `check-out`'s MR/PR description. As implemented: `agents/implementation-verifier.md` and both skills' `SKILL.md`.
- **Why:** Server-side tests cannot observe rendering, so for a UI change they alone would claim a verification never performed. Running it regardless of the tests lets one fix pass see every failure. Project-defined because browser tools are not reliably available in every session, which pages and element states to check is project knowledge, and rendering in PAF would break project-agnostic skills and the zero-dependency rule.
- **Source:** #83.

**An explicit timeout for the verifier's commands**

- **Decision:** `implementation-verifier` sets an explicit Bash `timeout` on its commands instead of relying on a hook exception for the session's background-output directory. The hook's read-outside-root rule (§3) gets no exception for the session's background-output directory. As implemented: `agents/implementation-verifier.md`.
- **Why:**
  - A foreground Bash command that reaches its timeout (default 120 s) moves to the background, and its output goes to a file outside the project(12). Reading that file meets the hook's read-outside-root `ask`, a mid-run prompt, and in a headless run a denial and a fallback (§2, Headless agent runs). A measured `python3 -m unittest` run of this repository took 167 s (#189).
  - 600000 ms is the default effective ceiling for a foreground Bash command, `BASH_MAX_TIMEOUT_MS`(31), so a run that finishes within the headless helper's budget completes in the foreground.
  - The location of the background-output directory is undocumented; widening a security check onto an undocumented path is a guess.
- **Source:** (12) (31), #189.
- **Accepted risk:**
  - A suite slower than the timeout, or than the helper's budget, still does not finish in the foreground: it is reported as a failure or falls back to the Agent tool, as before.
  - A background subagent's command can move to the background after 180 s, before its timeout(12), so when the Agent-tool fallback runs the verifier in the background the explicit timeout does not prevent the prompt.
  - With `BASH_MAX_TIMEOUT_MS` set lower, the tool caps the 600000 ms; with `BASH_DEFAULT_TIMEOUT_MS` set higher, the fixed value is shorter than the effective maximum.

**Implementation-defined**

- **Decision:** How the affected area or module is determined (e.g. derived from the builder's reported `artifacts` plus project conventions) and the exact scoped and full commands are **project-specific and sourced from the project instructions** (§6) — not fixed by this architecture.
- **Why:** They are project knowledge, which PAF's skills and agents do not hold.
- **Source:** PAF design choice; no external source.

### `issue-validator` escalation

**Where the validator runs**

- **Decision:** `issue-validator` checks an issue's **factual claims**, against authoritative docs **and** the repository, and its **completeness** — never an implementation plan. It always runs in `create-issue`, on the drafted issue before it is posted; in `implement-issue` it runs **only for issues PAF did not already validate** — a shift-left pass plus a source-aware safety net. The validator never calls `gh` itself; the caller acts on its findings.
- **Why:** Validating the draft before it is posted catches a defect at the source rather than later, closing the gap where `issue-writer` (read-only, no web access) faithfully transcribes an unverified approach.
- **Source:** PAF design choice; no external source.

**What is checked**

- **Decision:** Both externally-verifiable claims (a CLI flag, an API signature, library behaviour, and the cited spec's caveats and scope limits, not just its headline rule) **and** repo-grounded ones (a named path that does not exist, a description of current behaviour that contradicts the code, an approach infeasible against the existing implementation). **Findings are bounded to factual/feasibility and completeness defects**, never implementation guidance (flag choices, edge-case handling, fixture design, output formatting). The boundary is owned by `agents/issue-validator.md`, so it applies wherever the agent runs. An epic is checked in the agent's narrower Epic scope (**High-level epic validation**, below).
- **Why:** Implementation guidance is decided later, against the live repository, not at validation time. Owning the boundary in the agent keeps it caller-agnostic (§2).
- **Source:** PAF design choice; no external source.

**Completeness**

- **Decision:** Every behaviour case a Decision or acceptance criterion — without a criteria section, a requirement or outcome the body states — touches must be covered by the issue. An issue that states no checkable outcome is itself a crucial open point. An uncovered case is an **open point** — a behaviour, output or scope choice the issue does not settle; a case listed under `### Open decisions` is open on purpose and is not one. A **crucial** open point — one that changes the Goal, an acceptance criterion, or the issue's in/out-of-scope statements — is a `severity: error` whose message starts `Uncovered:` (the same message-prefix convention as `issue-writer`'s `Undecided:`); any other is a `warning` whose message starts `Open decision:`. Behaviour only: how it is built (file layout, naming, edit structure, which files or code area) is never an open point, an incomplete file list is never a finding, and the validator never drafts or demands a plan.
- **Why:** Only a crucial open point changes what the work is checked against, so only it must be settled before the issue is posted or built. Any other is settled against the codebase in plan mode, where the context to settle it exists, and is shown at the plan-review gate (Crucial and open decisions, below).
- **Source:** #105, where five of six plan "deviations" restated consequences of the issue and the one real gap was an uncovered case; #156; #166.

**Scope discipline**

- **Decision:** The skill passes the whole draft and never skips the step; the validator owns which claims it checks (`agents/issue-validator.md`) — in an issue with the agent section, the factual claims in its `Context`, `Decisions`, `Constraints` and `Pitfalls` subsections. `Scope of changes` is the author's **hint**: an incomplete file list is never a finding and nothing there is a blocker.
- **Why:** `issue-writer` keeps every checkable technical fact in those subsections, so the concise human part carries none left unchecked. The implementer derives the real files from the issue's intent and the live repository.
- **Source:** PAF design choice; no external source.

**Findings handling**

- **Decision:** Nothing is posted before the findings are handled, and every finding has exactly **one** destination: a wrong fact whose correct value the finding states is fixed **in place**, where the body makes that same claim, never appended as a note; a new fact the implementer needs, or a wrong fact whose correct value is not stated, goes into the agent section's `### Context` as a claim to verify during implementation; a non-crucial open choice goes into `### Open decisions`; a crucial open choice is asked, whatever its severity; anything else is dropped. Crucial open choices are asked together in **one question phase** (`AskUserQuestion` takes at most four questions per call, so more than four take back-to-back calls within the phase) followed by **one update**, which re-validates only the claims that changed; at most two updates per part, and anything still open after that **stops the run and nothing is posted**. As implemented: step 4 of `skills/paf-shared/issue-core.md`, which `skills/paf-create-issue/SKILL.md` runs.
- **Why:** A spec whose body contradicts its own notes forces the implementer to guess which is right — the same factual/self-consistency rule `implement-issue` applies to review findings. The validator's message is data, so only its substitution is applied. Asking open choices as they arose added a writer and a validator run per round, and every extra main-thread call resent the conversation. Re-validating the whole draft makes a non-deterministic agent re-explore cleared text and produce fresh findings rather than confirm the fix. There is no review gate to adjudicate what is still open after the cap.
- **Source:** (20) for the `AskUserQuestion` four-questions-per-call limit; #116 — measured `create-issue` cost rose from about EUR 0.48 to EUR 1.05–1.50 per run as separate question rounds each added a writer and a validator run; #111, where an open choice graded as a warning was posted as a note and `implement-issue` stopped on it.

**Crucial and open decisions**

- **Decision:** A decision is **crucial** when it changes the Goal or the acceptance criteria — what the developer would observe or check when done, or what is in or out of scope; a split is one. `create-issue` asks only a crucial decision the prior discussion did not settle, before drafting or in the question phase. Every other open choice is written, undecided, into the agent section's `### Open decisions`, and never stops the run or blocks posting. `implement-issue` settles each one in plan mode against the codebase. The steps are in `skills/paf-create-issue/SKILL.md`, `skills/paf-shared/issue-core.md` and `skills/paf-implement-issue/SKILL.md`.
- **Why:** The developer runs `create-issue` after discussing the idea and expects the run to end with the issue link; asking every open choice produced ten or more questions, some of which the developer could not answer without codebase context. A choice that leaves the acceptance criteria met is better settled where that context exists — the planner's — and the plan-review gate keeps every resolution visible to the developer before any code is written.
- **Source:** #156; (33) — a good story is Negotiable: its details are co-created during development.

**No review gate**

- **Decision:** `create-issue` has no review gate: only crucial decisions are put to the developer (Crucial and open decisions, above), so an issue with no crucial decision left to ask is posted directly.
- **Why:** The draft then holds the developer's decisions and open decisions named as such, and the developer reviews the posted issue at the skill boundary (§2, The skill boundaries are the primary gates).
- **Source:** PAF design choice; no external source.

**PAF-validated heading**

- **Decision:** The cross-skill contract, defined here: every issue `create-issue` or `create-issues-from-epic` posts, and every issue `upgrade-issue-to-paf` upgrades, carries an agent section headed by a line reading exactly `## For implementation agent`, written by `issue-writer` (`agents/issue-writer.md`). It is `implement-issue`'s signal that PAF already validated the issue. Because the heading is the contract, `issue-writer` never rewords it and `implement-issue` matches the whole line exactly.
- **Why:** A plain CommonMark ATX heading renders on both providers and survives any rendering, so fetching the issue through `paf-vcs` stays a one-liner. The heading stays outside the collapsed block that wraps the section's content (see **Collapsed agent section**), so this holds unchanged.
- **Source:** PAF design choice. Verified: the non-interactive output of `gh issue view` and of `glab issue view` is the raw issue body (`glab` 1.97.0, empirically against a public gitlab.com issue: the printed body equals the API `description` verbatim).

**Collapsed agent section**

- **Decision:** Everything under the agent-section heading sits in one `<details>`/`<summary>` block; the heading stays a visible line outside it. `<details>`/`<summary>` are the only raw HTML an issue may carry, and only as this wrapper. Applies to newly created issues; posted issues are not rewritten. As implemented: the Issue template of `agents/issue-writer.md` and steps 4–5 of `skills/paf-shared/issue-core.md`.
- **Why:** A human reader sees the short human part at a glance, while `implement-issue` still gets the full raw body and the exact heading line. Both providers render the block collapsed by default with the Markdown inside rendered, and GitLab allows `details` and `summary` past its sanitizer. The earlier ban (#101) rested on GitHub support being unverified; it is now documented. Other raw HTML stays banned because both providers sanitize raw HTML against their own allowlists.
- **Source:** #167; (41) GitHub collapsed sections; (42) GitLab Flavored Markdown, Collapsible section.

**Append-only upgrade of an existing issue**

- **Decision:** `upgrade-issue-to-paf` brings an existing issue — typically hand-written by someone else — up to PAF quality by running `create-issue`'s draft, validate and resolve pipeline on it and appending the result after the author's description, which is never rewritten, reworded or reordered. The collapsed agent section is always appended. Neither provider CLI can append, so `paf-vcs edit-issue --append` replaces the whole description with the description it has just fetched from the provider's JSON, unchanged, plus the appendix; the model never retypes the original. A finding against the author's text becomes a correction line in the agent section's Context, and a crucial gap in the author's Goal, scope or acceptance criteria is recorded under Open decisions, never asked. An issue that already carries the agent-section heading is left alone. As implemented: `skills/paf-upgrade-issue-to-paf/SKILL.md` and `cmd_edit_issue` in `skills/paf-shared/paf-vcs`.
- **Why:** `implement-issue` can work on a hand-written issue, but it then validates the issue itself and gets no implementation context; upgrading it first gives it a PAF issue without writing a new one or taking over the author's text. Text the model retyped could differ from the original (Posted text is never retyped, §2), so the adapter, not the model, writes the original back. Rewriting is the only way to answer a question about the author's text, so such questions are not asked.
- **Source:** #172; (43) `gh issue edit` (`--body`, `--body-file`: set the new body); (44) `glab issue update` (`--description`); (45) GitLab REST API, Issues (`description`, `null` when empty); (46) `gh issue view` (`--json body`).
- **Accepted risk:** No concurrency check: an edit made to the description between the fetch and the write, a few hundred milliseconds apart inside one `paf-vcs` call, is overwritten. The issue is a finished issue, and concurrent edits were rejected as unrealistic.

**Acceptance criteria added only when the author wrote none**

- **Decision:** When the issue has an acceptance-criteria section — recognised by what it says, whatever its heading, with the rule `implement-issue` uses — those criteria stay the spec unchanged: never modified, extended or asked about, and an uncovered case about them goes under Open decisions. Only when there is none does `upgrade-issue-to-paf` conclude criteria from the issue's content and append a visible `## Acceptance criteria` section before the agent section; crucial questions apply only to these drafted criteria. As implemented: steps 1 and 5 of `skills/paf-upgrade-issue-to-paf/SKILL.md`.
- **Why:** `implement-issue` stops an issue that carries the agent section but no acceptance criteria, so an upgraded issue must always have them. A gap in an otherwise finished issue is the author's, and `implement-issue` tests against the author's criteria, so it is recorded for the planner rather than silently changing what the work is checked against.
- **Source:** #172; PAF design choice.

**Heading present**

- **Decision:** `implement-issue` skips the validator and goes to plan mode, which starts from the agent section's Context (and Scope of changes) as a hint of the code area; where the code differs, the plan works from the real code, unreported. The plan builds only what the issue states, plus the issue's open decisions, which it settles against the codebase and lists in their own brief plan part; a must-have item the issue missed is listed in its own plan part and agreed by approving the plan, and only something the code makes impossible stops the run. As implemented: the read and plan steps of `skills/paf-implement-issue/SKILL.md`.
- **Why:** The issue was already validated in `create-issue`, `create-issues-from-epic` or `upgrade-issue-to-paf`. Re-validating it is redundant, and because same-definition agents are non-deterministic it could "block" an issue PAF had already validated — the recurring validated-then-disabled failure.
- **Source:** PAF design choice; no external source.

**Heading absent**

- **Decision:** A hand-written issue, or one created outside PAF, gets the validator as its only validation. `implement-issue` posts only the actual findings as an issue comment, none when there are none, never the verdict or a recap of confirmed claims. A crucial completeness (`Uncovered:`) blocker always stops the run, with no approve-and-fold option; a non-crucial one (an `Open decision:` warning) is settled in plan mode like an issue's open decisions. A factual `severity: error` is put to the developer, quoting the findings, to fold into the plan or stop; a missing answer counts as stop, never auto-approved. `warning` findings are carried into the plan. As implemented: the validation steps of `skills/paf-implement-issue/SKILL.md`.
- **Why:** A crucial open behaviour case changes what the work is checked against, so it is settled in the issue; any other is settled in the plan (Crucial and open decisions). Such an issue is only required to state a checkable outcome — under any heading, or in its body — so "crucial" is judged by its criteria (or the body's requirements) and by the in/out-of-scope statements anywhere in the issue, and a missing Goal section changes nothing. The files an issue names are only a hint decided in plan mode, so a factual blocker is the developer's call rather than an automatic halt.
- **Source:** PAF design choice; no external source.

**Accepted residual risk (false skip)**

- **Decision:** The skip rests on the heading, which is content in the issue body; the compensating control is the plan-review gate (`ExitPlanMode`), where the concrete plan is scrutinised against the live repository before any code is written.
- **Why:** An infeasible approach surfaces at the plan-review gate regardless of how the issue was validated. Re-validating the edge cases below is traded for never re-validating a PAF issue and never hitting the non-deterministic false blocker.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** Two symmetric false-skip cases. (1) *Heading survives manual edits* — an issue PAF authored and a developer then edited after creation still carries it and is skipped at implementation time. (2) *Coincidental content* — a hand-written issue that happens to contain a line reading exactly `## For implementation agent` would be mistaken for a validated one and skip the validator that is otherwise its only check; matching the whole line exactly makes this unlikely but not impossible. An accepted limit, not a closed hole.

### Epics (`create-epic`)

**Epics drafted by a helper skill**

- **Decision:** `create-epic` is a helper skill that turns a discussed topic spanning a whole feature into an epic: a noun-phrase title, then Problem, Goal, Approach, Core technical decisions (only the decisions that bind the whole epic), the planned issues in implementation order, and Sources. It has no acceptance criteria and no agent section, and it never creates or links issues. It reuses `issue-writer` and `issue-validator` through an Epic mode and an Epic scope in their definitions instead of adding agents. As implemented: `skills/paf-create-epic/SKILL.md`, and the Epic mode and Epic scope of `agents/issue-writer.md` and `agents/issue-validator.md`.
- **Why:** It is used rarely and sits outside the pipeline (§2, Three skill kinds). An epic names a topic, not a task, and is never implemented itself — its issues are — so it carries only what the later `create-issues-from-epic` run needs. A decision only one planned issue implements is left out of the epic, so it is stated once, in that issue, when it is created. The breakdown follows the same INVEST rule as `create-issue`'s split triage, so that run can take the list as its split. Drafting and fact-checking are the same skills as for an issue, as with `upgrade-issue-to-paf`, which reuses `issue-writer` the same way.
- **Source:** #176; (33).

**Planned-issue dependencies by entry number**

- **Decision:** A planned issue's `Depends on:` names the earlier entries it depends on by their plain number in the list, not by topic title — the only format, the topic-based one is accepted nowhere — and stays on its own line under the entry. As implemented: the Epic mode of `agents/issue-writer.md`, `skills/paf-create-epic/SKILL.md` and `skills/paf-create-issues-from-epic/SKILL.md`.
- **Why:** Topic titles made the lines long and repeated what the list already holds. A `#` prefix is avoided because `#N` links to a real issue on GitLab and to an issue or pull request on GitHub. An indented line under a list item joins the description through a soft line break, so it renders on the same line; a backslash hard break is visible in the source and survives editors, where a two-space hard break is invisible and often stripped.
- **Source:** #186; (60); (61); (62).

### Issues from an epic (`create-issues-from-epic`)

**A helper skill creates an epic's issues**

- **Decision:** `create-issues-from-epic` is a helper skill that takes an epic's number, reads the epic, and creates every issue its planned-issues list names in one run: the list is the split, its order is the posting order, and its "Depends on" entry numbers become `Depends on #N` link lines. Each part is drafted from the epic's description, its own entry, and the earlier entries with their drafts, and — in the same session as the epic's discussion — the issue-specific decisions the conversation settles. Each posted issue is attached to the epic natively. It reports cost with the per-issue ledger split of a `create-issue` split run. As implemented: `skills/paf-create-issues-from-epic/SKILL.md`.
- **Why:** A separate skill keeps `create-issue` free of epic-specific input handling. The developer confirmed the breakdown with the INVEST rule when the epic was created, so asking again would repeat a settled decision; creating all issues in one run is what lets each be drafted knowing what the earlier ones do. The run is otherwise `create-issue`'s, so it runs the shared core (§2, Shared issue core).
- **Source:** #178; #176; #177; (33).

**No split confirmation and no step-1 decision gate**

- **Decision:** The run asks no question before drafting. Crucial decisions come only through the core's single question phase; every other open choice goes to an issue's Open decisions.
- **Why:** Epic-wide decisions and the list were settled at epic creation; issue-specific ones come from the shared session, and what remains open is the core's existing channel (question phase or Open decisions).
- **Source:** #178.

**GitLab: child issues through the Epic Issues REST API**

- **Decision:** On GitLab the epic is read with `GET /groups/:id/epics/:epic_iid`, its attached issues are listed with `GET /groups/:id/epics/:epic_iid/issues`, and each posted issue is attached with `POST /groups/:id/epics/:epic_iid/issues/:issue_id`, all through `glab api --hostname gitlab.com` on the origin project's group. `:issue_id` is the issue's global `id`, read first with `GET /projects/:id/issues/:issue_iid`. As implemented: `cmd_view_epic` and `cmd_add_to_epic` in `skills/paf-shared/paf-vcs`.
- **Why:** `create-epic` creates the epic through the Epics REST API (Epics, above), and the epic's `iid` is what the developer has; the Epics API documents that only the `iid` matches between a legacy epic and its work item, so staying on the same API keeps reading and attaching consistent with creation. The Epic Issues API example shows `:issue_id` is the global `id`, not the `iid` `paf-vcs create-issue` captures, hence the lookup.
- **Source:** (48); (55); (56).
- **Accepted risk:** (a) The Epics and Epic Issues REST APIs are deprecated since GitLab 17.0 and planned for removal in API v5; this moves to the Work Items API together with `create-epic`. (b) GitLab may rate-limit adding child items (300 a minute per user, `429`, behind the `work_item_hierarchy_add_children_limits` flag, off by default); a `429` is a failed attach, handled below. (c) Verified against the documentation, not against a live group.

**GitHub: sub-issues through the REST API**

- **Decision:** On GitHub the epic is an issue, read with `GET /repos/{owner}/{repo}/issues/:number` (an answer with a `pull_request` key is refused), its sub-issues are listed with `GET …/issues/:number/sub_issues`, and each posted issue is attached with `POST …/issues/:number/sub_issues` and `sub_issue_id` set to the issue's `id`, read first with the same issue endpoint. All go through `gh api`, with `-F` so the id is sent as a JSON integer. As implemented: `cmd_view_epic` and `cmd_add_to_epic` in `skills/paf-shared/paf-vcs`.
- **Why:** `sub_issue_id` is the issue's integer `id`, not its number. The CLI's own `--parent` option needs GitHub CLI 2.94.0 or later; the REST endpoint works with any `gh` that has `gh api`, so PAF adds no CLI version requirement.
- **Source:** (57); (58); (59).

**Re-runs and failed attaches**

- **Decision:** When the epic already has any child issue or sub-issue, the run stops before drafting and posts nothing. When an attach fails after an issue was posted, the issue stays posted, the run attaches the rest, and lists each failed attach with its error for the developer; it never retries or re-posts.
- **Why:** An epic with attached issues was already (partly) processed, and matching drafted titles against existing issues would be guesswork, so a second set of duplicate issues is the risk to avoid. A posted issue cannot be un-posted, and stopping on one failed attach would leave the later issues unposted for no gain; attaching by hand is one action per listed issue.
- **Source:** #178.

**High-level epic validation**

- **Decision:** An epic is validated only for high-level facts and contradictions: that the libraries, technologies and services it names exist and do what it says, that its core decisions fit together, and that its parts contradict neither each other nor the decisions. No repository check and no completeness check. A wrong fact whose correct value is stated is fixed in place; a contradiction, or a wrong fact without a stated value, is shown to the developer at the breakpoint; warnings are dropped.
- **Why:** The core decisions were already tested in a proof of concept or discussion, and each issue gets the full validation in its own `create-issue` run, against the repository as it then stands.
- **Source:** #176.

**One breakpoint: the planned issues**

- **Decision:** `create-epic` has exactly one developer breakpoint, after validation and before posting: the planned issues, plus any contradiction to resolve, confirmed or changed. A change redrafts the epic and re-validates only the changed parts, with no cap. An input too thin to draft from, a project value that cannot be found, or a namespace that cannot host an epic stops the run with a message; a stop is not a question phase.
- **Why:** Modelled on `create-issue`'s split prompt: the breakdown is the decision an epic exists to record, and only the developer can settle a real contradiction. Re-validating only the delta follows `create-issue`'s update rule (Findings handling, above).
- **Source:** #176.

**GitLab group epic through the Epics REST API**

- **Decision:** On GitLab the epic is a native epic in the group that holds the origin project — the project path minus its last segment — created with `POST /groups/:id/epics` through `glab api --hostname gitlab.com`, like a merge request. Before the breakpoint, `paf-vcs check-epic` decides whether the namespace can host one: unavailable only when the Namespaces API reports `kind: user`, or `GET /groups/:id/epics` answers HTTP 403, read from the status line `glab api --include` prints first; any other answer is a plain failure. Then the run stops and posts nothing — never a GitLab issue instead. On GitHub, which has no epic entity, the epic is an issue, with no label. As implemented: `cmd_check_epic` and `cmd_create_epic` in `skills/paf-shared/paf-vcs`.
- **Why:** GitLab epics are group-level and need a Premium or Ultimate group. The Epics REST API is the one GitLab API whose documentation states both the created epic's `iid` and `web_url` and a "not available" status (403). `glab work-items create` is marked experimental in `glab` 1.97.0, and the work-item GraphQL documentation shows neither those fields in its create example nor an availability signal. Checking before the breakpoint means the developer never confirms an epic that cannot be posted, and keeping 403 as the only "unavailable" answer keeps an authentication or network failure from being reported as missing epics. The developer decided an epic must not silently become something else.
- **Source:** #176; (48) Epics API; (49) Namespaces API; (50) REST pagination; (51) `glab api` source; (52) `glab work-items create`; (53) epic work items migration guide.
- **Accepted risk:** (a) The Epics REST API is deprecated since GitLab 17.0 and planned for removal in API v5; GitLab recommends the Work Items API from 18.1, so this must move there before v5. (b) A 403 on the epics list for another reason would read as "not available"; the Namespaces call before it fails first on a token without API access, which narrows this. (c) Verified against the documentation and the `glab` 1.97.0 source, not against a live group: no authenticated `glab` was available.

### Reviewing an existing MR/PR (`review`)

**A helper skill reviews someone else's MR/PR**

- **Decision:** `review` is a helper skill that takes an MR/PR number and an optional issue number, reviews the MR/PR with the five code reviewers — plus `quality-assurer` when an issue is known — and posts the findings the developer keeps. It checks the MR/PR head out in the developer's current checkout, into the local branch `review/<n>`, fetched from `pull/<n>/head` (GitHub) or `merge-requests/<n>/head` (GitLab) and reset to the fetched head when the branch already exists, and leaves it checked out. It stops before changing anything when the working tree is not clean. It touches no other skill or agent; `paf-vcs` and `paf-review-input.py` gain verbs and a flag that leave every existing call unchanged. As implemented: `skills/paf-review/SKILL.md`, the MR/PR verbs of `skills/paf-shared/paf-vcs`, and `--change-request` in `skills/paf-shared/paf-review-input.py`.
- **Why:** A developer reviewing a foreign change had no PAF support, though PAF already has the reviewers. Checking out in the current checkout lets the developer test the change in their usual environment. Both head refs cover MR/PRs from forks. Resetting `review/<n>` makes a re-run after the author's fixes review the new head, and a clean tree, with a switch that never overwrites an ignored file, means the switch can lose nothing.
- **Source:** #197; (63) GitHub, checking out pull requests locally; (64) GitLab, check out a merge request locally, forks included; (65) git-switch `-C`.

**The linked issue: argument, closing references, closing keywords**

- **Decision:** An explicit issue argument is used. Otherwise the issues the MR/PR closes are read from the platform — GitHub `closingIssuesReferences`, GitLab `closes_issues` — and, when that list is empty, from the closing keywords (`close`, `fix`, `resolve` and their forms, followed by `#<n>`) in the MR/PR description. Exactly one issue is used; none or several means a review without a fulfilment check.
- **Why:** GitHub links an issue through a closing keyword only when the pull request targets the default branch, so a PR into `develop` reports no closing reference even when its description says `Closes #n`. A bare `#n` mention is not a closing claim, so it is not read. Several candidates cannot be told apart without guessing.
- **Source:** (66) GitHub, linking a pull request to an issue; (67) GitLab MR API.

**The review base is the merge base with the target**

- **Decision:** The review diffs the MR/PR head against the merge base of the head and the MR/PR's target branch as the platform reports it, not against the target's tip and not against the project's base branch.
- **Why:** `paf-review-input.py` diffs against the commit it is given. Against the target's tip, every change merged into the target since the MR/PR branched off would read as a reversed edit of the MR/PR. The merge base gives exactly the MR/PR's own changes — what GitHub's pull request diff shows — and the same lines the inline comments are placed on.
- **Source:** (68) git-merge-base.

**Earlier review threads in the review input**

- **Decision:** The review input file of a `review` run carries a fourth block: the MR/PR's earlier review threads, with their comments, replies and resolved state, and on GitHub its plain PR comments (where findings that have no place in the diff are posted, and which have no resolved state), written by `paf-review-input.py` from `paf-vcs list-review-threads` output, never retyped by the model. Its fixed text tells the reviewer not to repeat a finding an open thread already raises and not to re-raise one the author answered unless the answer is wrong. The developer re-runs the review only after the author has resolved every thread, so the gate lists only new findings and never gates on an unresolved earlier thread; a plain PR comment cannot be resolved, so the reviewers judge from its text and the replies whether it is still open.
- **Why:** A re-run after the author's fixes otherwise repeats the earlier round's findings, including those the author argued convincingly against. On GitHub the resolved state is only in GraphQL (`PullRequestReviewThread.isResolved`); GitLab has it per note in its Discussions API. A finding posted as a plain PR comment is only in `PullRequest.comments`, so a re-run that skipped it would repeat it.
- **Source:** #197; (69) GitHub GraphQL `PullRequestReviewThread`; (70) GitLab Discussions API; (77) GitHub GraphQL `PullRequest.comments`; §4 (Input delivery).

**Clean means nothing kept**

- **Decision:** The MR/PR is clean only when the developer keeps no finding at the gate. Any kept finding, an `error` or a `warning`, makes it not clean.
- **Why:** This deliberately differs from the severity semantics (§4), where a `warning` does not block: what the developer keeps is what they ask the author to change, and a change request with nothing to change, or an approval with open requests, would contradict itself.
- **Source:** #197.

**One thread per finding, no review state, never an approval**

- **Decision:** Findings that different reviewers raise on the identical location with the same fix are combined into one finding before the gate — one original message, unchanged, the higher severity, and every raising area in its area label. Each kept finding is posted as its own thread, inline when its location allows it, and without its severity. No review state and no summary are posted, so nothing requests changes. The reviewers are told the location and message rules in `review`'s own prompt only. A clean run posts one plain comment instead, once the pre-merge validation and the manual-test walkthrough have passed (below). PAF never posts a formal approval: the developer approves by hand. As implemented: steps 5, 6 and 9 of `skills/paf-review/SKILL.md` and `post-review` in `skills/paf-shared/paf-vcs`.
- **Why:** On a real GitLab MR, 9 of 15 kept findings missed inline placement and went into one combined summary of long paragraphs; it was unreadable, gave no thread per point to discuss or resolve, and the developer deleted it. A thread per finding is discussed and resolved on its own. The severity was always `warning` there and told the author nothing, while the area label says what kind of remark it is; an inline position already gives the file and line. Most findings missed inline placement because reviewer locations were not repository-root paths, were ranges, or held several places, so the reviewers are told the location form instead of `post-review` guessing a path. GitHub's batched review accepts no `subject_type` in its `comments[]`, so file-level comments need the single-comment endpoint, and posting no batch means no review state. Only added lines are commentable with the new-side line alone — an unchanged line needs its old-side line too on GitLab — so a location, or a range, not wholly on added lines is not placed inline rather than risking a rejected post. A plain code block, not a platform suggestion block, works the same on both platforms. GitLab's `ids` keep the developer's own pending drafts unpublished. Reviewer lenses overlap (`code-simplifier` and `conformance-reviewer`): on a real run each raised the same two findings on the same lines with the same fix, the developer kept all four, and the MR got duplicate inline threads that were deleted by hand. Combining only an identical location with the same fix never hides a finding — every raising area stays on the entry — and the higher severity never understates it. The orchestrator judges it, because a finding has no fix field and its location is free text, so no deterministic comparison exists; overlapping ranges are not combined, as they can hold different problems.
- **Source:** #197; #201; #207; (71) GitHub REST, create a review; (72) GitLab Draft Notes API; (73) GitLab Notes API; (74) GitHub REST, create a review comment; (75) GitHub REST, create an issue comment; (76) GitLab Discussions API, a thread in the merge request diff.
- **Accepted risk:** (a) One GitHub request per finding can stop part-way on a large review — GitHub documents that creating content too quickly may hit secondary rate limits; the error names the findings that went up and those that did not. (b) A GitLab draft note rejected partway leaves the drafts created before it unpublished — visible only to the developer, who deletes them; the error says so. (c) The `_0_` old-line part of the GitLab range line code is not the documented example (which repeats the line number); it rests on the developer's earlier GitLab review skill posting ranges this way on real merge requests. (d) Whether GitHub attaches a standalone review comment to a review it creates implicitly is not documented; that endpoint takes no review event, so no change request is posted.

**The checked-out MR/PR code is untrusted**

- **Decision:** `review` runs its reviewers as headless `claude -p --agent <name>` runs inside the checkout of the MR/PR head, without restricting which settings sources they load.
- **Why:** The reviewers need the project's `CLAUDE.md` — `conformance-reviewer` checks the change against it — and Claude Code reads that, the project settings and the project agents from the working directory. Restricting the sources to the user's would drop the project instructions from the review, and whether the project agents are then still ignored is not documented for the CLI; no restriction is built on an unverified flag behaviour.
- **Source:** #197; Claude Code documentation, settings and sub-agents (code.claude.com/docs).
- **Accepted risk:** An MR/PR can carry `.claude/settings.json` hooks or `.claude/agents/*.md` that take effect once `review/<n>` is checked out — in the reviewers' headless runs, in an Agent-tool re-run, and in the developer's own running session. Claude Code watches the settings files and the agent folders and applies an edit to the running session, and a project agent outranks a user-level one of the same name (Claude Code documentation, settings and sub-agents). Restricting only the reviewer runs therefore cannot close it: the exposure follows from checking out in the developer's current checkout (the decision above), so it is accepted. The developer chose to review that MR/PR and runs the skill on code they decided to look at; `docs/skills/review.md` warns that `review/<n>` holds untrusted code.

**Pre-merge validation before the success comment**

- **Decision:** After a clean gate, and before any test data is prepared, `review` runs the project's full pre-merge validation command. Failed tests that the output names are re-run once each on their own, as in `check-out` (Flaky tests, above); every one passing counts as a pass. Any other failure is posted as one `pre-merge` finding, a general thread with no review state, with no developer gate and no walkthrough, and the run ends. As implemented: step 7 of `skills/paf-review/SKILL.md`.
- **Why:** The pre-merge validation is a cheap, deterministic check, so it fails first, before the developer spends time on manual testing. A failing command is a result, not a judgement, so there is nothing for the developer to keep or drop. Running it before any data exists means the suite never runs against walkthrough records. A command that could not run (not found, environment down) produced no result, so it stops the run with nothing posted rather than blaming the MR/PR for the reviewer's environment.
- **Source:** #198; #121 (the isolated re-run).
- **Accepted risk:** The pre-merge validation and the test-data commands run the MR/PR author's code with the developer's privileges. This follows from checking the MR/PR out in the developer's current checkout (The checked-out MR/PR code is untrusted, above); the developer chose to review it.

**A review never fixes**

- **Decision:** `review` never edits the MR/PR's code and never runs the project's auto-fix command, not even on a pre-merge failure. As implemented: step 7 of `skills/paf-review/SKILL.md`.
- **Why:** A review reports on the MR/PR as its author left it; a fix made during the review would be neither the author's change nor reviewed.
- **Source:** #198.

**Interactive manual-test walkthrough**

- **Decision:** On a passing pre-merge validation, `review` derives manual test cases from the issue's acceptance criteria — the MR/PR description when there is no issue — and the diff, and asks the developer about one case at a time, stating the next case only after the developer has marked the current one passed or failed, with what they observed. A failed case is noted and the walkthrough continues. Any failed case is posted as a finding, with its steps and the developer's observation; the success comment is posted only when every case passed, and lists them. As implemented: steps 8 and 9 of `skills/paf-review/SKILL.md`.
- **Why:** A review of the diff and the issue cannot show that the change works in use. One case at a time, rather than a "How to test" list, means the developer always knows the exact next step, and a failure noted without stopping lets one walkthrough report every failed scenario.
- **Source:** #198.

**Test data from the project's own code; only its own records removed**

- **Decision:** `review` creates the data a case needs through the project's own code paths — the framework's shell and ORM, existing fixtures or seed files, management commands or CLI, test factories — worked out from the repository on each run, never raw SQL and never a new file in the working tree. It notes every record it creates in its own context and, at the end of the walkthrough whatever the outcome, removes exactly those records, newest first, by key, through the project's own code, reporting any it could not remove. Data the application created while the developer tested is neither tracked nor removed. As implemented: step 8 of `skills/paf-review/SKILL.md`.
- **Why:** Working the method out on each run keeps the skill project-agnostic without a new content area in the project instructions, which `init` would then have to check. The project's own code keeps the application's invariants that raw SQL bypasses. Removing only the records it created leaves the developer's testing untouched, and a list in the run's own context needs no new helper: creation and removal happen in the same run.
- **Source:** #198.
- **Accepted risk:** (a) Removing a record through the framework may cascade to records that reference it, including ones the application created during testing; PAF does not inspect the data model. (b) A session that ends abnormally mid-walkthrough loses the list and leaves its records in place.

**Cost reported, no ledger entry**

- **Decision:** A `review` run reports its cost, last, on a stop too, but writes no ledger entry: it marks and records with neither an issue number nor a branch, like `create-epic`. As implemented: steps 1 and 10 of `skills/paf-review/SKILL.md`.
- **Why:** It invokes agents, so it is not exempt (Cost reporting, below). The MR/PR it reviews is not a feature of this developer's pipeline, so no `/paf:check-out` would ever total or clear a ledger for it.
- **Source:** #197.

### Reporting a PAF problem (`report-paf-problem`)

**A helper skill files a PAF bug or suggestion, without asking**

- **Decision:** `report-paf-problem` is a helper skill that drafts a bug report or a suggestion about PAF from the conversation and an optional description, decides the type itself, and posts it to the PAF repository straight away — no preview, no confirmation, no question. The main thread drafts it and invokes no agents, so it reports no cost (Cost reporting, below). When nothing in the conversation or the description concerns PAF, it stops and posts nothing. As implemented: `skills/paf-report-paf-problem/SKILL.md`.
- **Why:** A user who hits a PAF problem had no built-in way to tell the maintainer, and the details are lost once they leave the session. Asking nothing keeps the report one command away; the maintainer triages every report and brings the valid ones to PAF format with `upgrade-issue-to-paf`, so a weak report costs a triage, not a wrong change.
- **Source:** #202.

**A fixed target, through a `paf-vcs` verb**

- **Decision:** `paf-vcs report-paf-problem` posts to the PAF repository on GitHub, named once in the verb as `github.com/<owner>/<repo>`, whatever the project's `origin` remote is and when there is none; it is the only verb that ignores the origin. It requires `gh` installed and authenticated and stops with `require_cli`'s message otherwise, posting nothing. `scripts/install.sh` keeps its own clone URL of the same repository. As implemented: `cmd_report_paf_problem` in `skills/paf-shared/paf-vcs`.
- **Why:** A report about PAF belongs to PAF, not to the project it was found in — a GitLab project or one with no remote included. A verb, rather than `gh` called from the skill, keeps provider calls in the adapter and is testable like every other verb; the skill never names the repository. The host is part of the `--repo` value because `gh` accepts `[HOST/]OWNER/REPO`, so a `GH_HOST` setting cannot redirect a report. GitHub's REST page for creating an issue does not say authentication is required, so it was checked: an unauthenticated `POST /repos/<owner>/<repo>/issues` to the PAF repository answers `401` (2026-12-17), and `gh` itself refuses to act when signed out.
- **Source:** #202; (78) `gh issue create`; (79) GitHub REST API, create an issue; (80) `gh auth status`; the 401 check above.
- **Accepted risk:** The repository is stated twice — in the verb and as the installer's clone URL. The installer runs standalone (`curl | bash`) before any PAF file exists, so it cannot read the verb's value, as with its `settings.json` snippet (§3).

**The type is a title prefix, never a label**

- **Decision:** The report's title carries its type as a prefix, and no label is set. As implemented: `cmd_report_paf_problem` in `skills/paf-shared/paf-vcs`.
- **Why:** GitHub lets only users with push access set labels, a milestone, assignees or an issue type on a new issue, and silently drops them for everyone else — so a reporter's label would vanish without an error. A title prefix survives for any reporter.
- **Source:** #202; (79) GitHub REST API, create an issue.

**No project details in the report**

- **Decision:** The title and body describe PAF only: no repository, group, host, path, branch, project issue number, file name, code or business detail of the reporter's project. Credentials and secrets are never included. Error text keeps its wording with project parts replaced by placeholders. The provider kind and PAF's own names may stay. As implemented: step 3 of `skills/paf-report-paf-problem/SKILL.md`.
- **Why:** PAF is project-agnostic, so a real PAF problem shows in any project and its fix must be universal; the source project adds nothing to evaluate it. The PAF repository is public, so anything posted is exposed.
- **Source:** #202.
- **Accepted risk:** The redaction is the model's judgement, and the report has no preview by design, so a project detail it misses is posted publicly. Only the PAF maintainer can delete the issue or its edit history, so a reporter who spots a leak must ask the maintainer.

**The installed PAF version is appended by the verb**

- **Decision:** The verb, not the model, appends the installed PAF version to the report. It reads the `VERSION` file the installer writes under the PAF config directory, honouring `CLAUDE_CONFIG_DIR` as the installer does, and falls back to a stated "unknown" when the file is missing, unreadable or empty. As implemented: `cmd_report_paf_problem` in `skills/paf-shared/paf-vcs`.
- **Why:** The maintainer needs the version to reproduce a report. Reading it in the verb makes it deterministic and testable rather than retyped by the model, and only the value is written, never the path, which would hold the reporter's home directory.
- **Source:** #202; `scripts/install.sh`.

### Malformed-contract escalation

**Defensive parsing**

- **Decision:** The skill extracts the **last** fenced YAML block from an agent's report and validates its required keys and enum values; on any missing block, parse error, missing required key, or invalid enum value it **stops and escalates to the developer, including the agent's raw output**. It never proceeds on a partial or guessed parse. As implemented: `skills/paf-shared/output-contract.md`.
- **Why:** The whole pipeline depends on the contract, and the raw output makes the failure diagnosable.
- **Source:** PAF design choice; no external source.

**Missing `artifacts` defaults to `[]`**

- **Decision:** A report without an `artifacts` key is read as `artifacts: []`, silently — no notice and no deviation line. It is the only key defaulted; `agent`, `status`, `summary` and `issues` stay required, and agents are still told to always include `artifacts`. As implemented: `skills/paf-shared/output-contract.md`.
- **Why:** No skill reads `artifacts`, so nothing is lost when it is missing, yet the omission stopped a run after the code was built, tested and reviewed; prompting with the full schema has not prevented it. `issues` is not defaulted because, as the last key, its absence is how a report cut off before it is caught (Unclosed fence, below).
- **Source:** #145 (developer's decision), from saved transcripts: of about 104 agent reports (2026-10-10 to 2026-11-17), 2 omitted a required key, both `artifacts`, both from a read-only agent.

**Advisory exception — `convention-suggester`**

- **Decision:** A missing or malformed report from `convention-suggester`, or a `status` other than `success`, does not stop `check-out`: the convention suggestions are skipped, one deviation line in the final output says so, and the run continues. It is the only agent whose output is exempt from the stop above. As implemented: the safety-net step of `skills/paf-check-out/SKILL.md`.
- **Why:** The suggestions are an optional improvement to the project instructions, never a gate on shipping work that was already reviewed and accepted; stopping the ship over them would trade the feature for a nicety. The deviation line keeps the skip visible.
- **Source:** #130 (developer's decision).

**Unclosed fence**

- **Decision:** A block with no closing fence runs to the end of the report, so it is extracted and validated, not treated as missing; if it passes, the run continues and the developer is told the report may be truncated, here and in the run's final report. As implemented: `skills/paf-shared/output-contract.md`.
- **Why:** That is what CommonMark specifies for an unclosed fence, so it is not a guess at the block's boundary; stopping on one threw away complete reports.
- **Source:** (19)
- **Accepted risk:** The closing fence is the only sign a report was not cut off. `issues` is the last key, so a cut before it fails on a missing key and a cut inside a quoted value fails to parse, but a cut between two `issues` entries validates with findings lost. Telling the developer surfaces that case rather than closing it.

### Cost reporting

**Every skill reports its cost, with an exemption list**

- **Decision:** Every skill run ends with a single report of the **token cost of that invocation**, except the skills listed here:
  - `init` — a setup and health check run before any feature exists, so there is no issue to key a ledger entry on (below).
  - helper skills that invoke no agents ([Three skill kinds](#human-interception-model)) — they run outside the feature pipeline, so their cost is near zero and there is no feature to attribute it to.

  A new skill reports cost by default; exempting one means adding it to this list with its reason.
- **Why:** Reporting is the default, so an exemption is a deliberate choice that carries its own reason.
- **Source:** PAF design choice; no external source.

**Measured from the transcript, not self-reported**

- **Decision:** Agents do not report cost; the skill computes it from the session transcript, which records per-message `usage` (input, output, cache-read, and cache-creation tokens) and `model`, so every message is priced at its own model's rates. The mechanism for attributing usage to individual agents is an implementation detail; the architecture requires only that the final total is reported. A headless agent run (§2, Headless agent runs) is priced from its own transcript with the same rates, into the row of the run that started it — its stopped row too — never from the run's own `total_cost_usd`, and never as a row of its own. As implemented: `skills/paf-shared/paf-report-cost.py`.
- **Why:** An agent cannot reliably count its own tokens (§4, No cost block), while the transcript holds exact per-message counts. One pricing path keeps every ledger row in the same EUR rates and token columns.
- **Source:** (7) (9)

**Per-invocation slice, not the whole session**

- **Decision:** Each run is priced as a disjoint slice of the transcript, from the mark it sets at its start onward, main-thread and subagent messages alike. As implemented: `skills/paf-shared/paf-report-cost.py`.
- **Why:** Several skills can run in **one** CLI session (Cross-skill cost aggregation, below): pricing the whole transcript would re-price an earlier skill's tokens and inflate the feature total, and a `create-issue` run inside a large multi-day session would price the entire session.
- **Source:** PAF design choice; no external source.

**Stopped runs are recovered, not lost**

- **Decision:** A run that stops before its cost step is still priced and added to its feature's ledger as a stopped run: its start marker carries its own attribution, and the cost helper closes an open marker on the next run of the same skill in that session and in `check-out`'s aggregation, ending its slice at the next PAF skill boundary in its session so it never overlaps a run recorded after it. Recovery lives in the cost helper, not in the skills' stop paths. As implemented: `skills/paf-shared/paf-report-cost.py`.
- **Why:** Stops are many and often unplanned, so a failure-path instruction could not be relied on.
- **Source:** PAF design choice; no external source.
- **Accepted risk:** Known limits — a run marked before its feature has any key cannot be attributed if it stops: a `create-issue` run that stops before posting (no issue number yet), or an `implement-issue` run without an issue number (it marks on the base branch, before the feature branch exists). A run still going in another session when `check-out` aggregates is recorded as stopped up to that moment, its later record pricing only what follows.

**Pricing is per model, not per snapshot**

- **Decision:** A model id is canonicalised before it is priced: a trailing snapshot date is stripped, so a dated snapshot and its alias are the same model at the same rate, and the price table's keys are dateless. As implemented: `skills/paf-shared/paf-report-cost.py` and `pricing.json`.
- **Why:** The model-id grammar makes a trailing eight-digit segment a snapshot date, not a version. A dated key could never match, and a dated snapshot of a priced model is then an exact match, not a fallback.
- **Source:** (10)

**Rates are per model, priced per request**

- **Decision:** Every model carries its own five rates, as the pricing page lists them, and a model priced by prompt length is priced per transcript message at the tier that message's prompt length selects.
- **Why:** Cache rates are not a fixed multiple of input across models — cache reads are 0.1x input on most models, 0.05x on Opus 5.5 and Sonnet 5.5, and 0.025x on Fable 5.2, Mythos 5.2, Fable 5.1 and Mythos 5.1. A model priced by prompt length (Haiku 5.5: up to / over 100,000 prompt tokens) is billed per request, counting all of its input tokens — cache reads and cache writes included — toward that length; every term of that sum is in each message's `usage`, so the tier is exact, not approximated.
- **Source:** (13)

**Unpriced models are never dropped**

- **Decision:** Tokens of a model still absent from the price table after canonicalisation are priced at the latest known rate of the same family (opus/sonnet/haiku), and the report flags that the price table must be updated.
- **Why:** An undercount is never silently produced.
- **Source:** PAF design choice; no external source.

**Currency**

- **Decision:** PAF reports cost in **EUR**, converted with a factory-maintained USD→EUR rate kept alongside the per-model price table; both are updated together and carry their source and date.
- **Why:** Anthropic bills in USD, so the rate and the price table change together.
- **Source:** PAF design choice; no external source.

**Tokens as well as money**

- **Decision:** The report shows the token breakdown — in, out, cached, total — beside the EUR cost, in both the CLI output and the PR.
- **Why:** Money alone hides whether a run was expensive because of volume or because of model choice; the counts are already collected for pricing, so surfacing them costs nothing.
- **Source:** PAF design choice; no external source.

#### Cross-skill cost aggregation

**Per-feature cost ledger**

- **Decision:** PAF maintains its own **per-feature cost ledger** that every run of the three main skills — `create-issue`, `implement-issue`, `check-out` — and of `upgrade-issue-to-paf` and `create-issues-from-epic` appends its per-invocation cost to. `create-epic` reports its cost but appends to no ledger (**Epic runs are not in a ledger**, below).
- **Why:** A feature spans the three main-skill runs, usually in separate Claude Code sessions, though `implement-issue` and `check-out` in particular often run back-to-back in one; Claude Code has no native cross-session cost aggregation.
- **Source:** PAF design choice; no external source.

**Epic runs are not in a ledger**

- **Decision:** A `create-epic` run reports its cost but writes no ledger entry: it marks and records with neither an issue number nor a branch, so the cost helper reports it without adding it to a feature. As implemented: steps 1 and 7 of `skills/paf-create-epic/SKILL.md`.
- **Why:** An epic is never checked out, so `check-out` would never total or remove its entry, and a GitLab epic's number is from a different sequence than issue numbers, so keying on it could collide with an issue's ledger.
- **Source:** #176.

**Keyed by issue number, or by branch when there is none**

- **Decision:** A feature with an issue is keyed by its number, and one without by its branch name; the issue number wins whenever both are known, so an issue-keyed feature keeps one ledger across all three skills. A split `create-issue` run that posts several issues shares its cost and token counts equally across their ledgers. PAF never stops or fails over a missing or malformed issue number: it falls back to the branch, and with neither a run's cost is still reported, just not added to a ledger. How each skill obtains the key is in its `SKILL.md`; the keying and the split are in `skills/paf-shared/paf-report-cost.py`.
- **Why:** Not every feature has an issue, and no part of a split run can be attributed to one issue.
- **Source:** PAF design choice; no external source.

**User-scoped, never in the project**

- **Decision:** The ledger lives under the user's `~/.claude/` namespace, not in the target repository — no `.paf/` directory, no gitignore entry. The hand-off fingerprints and snapshots (above) and the review and convention input files (§4, Input delivery) share this user scope.
- **Why:** It preserves PAF's project-agnostic principle: installing and running PAF leaves no trace in the project.
- **Source:** PAF design choice; no external source.

**State keyed by the shared repository**

- **Decision:** All of a feature's state — cost ledger, run markers, hand-off fingerprint and snapshot, review and convention input files — is keyed by the repository its git worktrees share, never by the working folder. Only the key is shared: the content still comes from the worktree the command runs in. One module derives the key for every helper, and the cost helper falls back to the current folder when git cannot name the repository. As implemented: `skills/paf-shared/paf_state.py`.
- **Why:** A feature can be implemented in a worktree and checked out in the main checkout. Keyed by folder, `check-out` found none of the state: it repeated the review, left the implementation out of the cost total, and orphaned the files. git names one common directory for all worktrees of a repository(27), printed absolute and canonical(26). For an ordinary main checkout the key equals the folder key used before, so its features in flight keep their state. A single module, because keys that drift apart between helpers would bring the defect back.
- **Source:** (26) (27); #212.
- **Accepted risk:** Two runs at the same time on the same issue, or two on a detached HEAD without an issue, in two worktrees share one review input file, and the last writer wins. State saved earlier under a worktree's or subdirectory's own key is neither migrated nor removed.

**Totalled at check-out**

- **Decision:** `check-out` records its own run, recovers any stopped run of the feature, sums every entry, writes the **total cost — with a per-skill breakdown — into the PR description**, then removes the ledger. As implemented: the cost and MR/PR steps of `skills/paf-check-out/SKILL.md`.
- **Why:** The PR reviewer never sees the CLI session, so the PR is where the whole feature's cost is shown.
- **Source:** PAF design choice; no external source.

**Graceful degradation**

- **Decision:** If the branch → issue-number mapping is unavailable, `check-out` totals the feature by its branch rather than failing.
- **Why:** Cost reporting never stops a run, as with the missing-issue fallback above.
- **Source:** PAF design choice; no external source.

**What the architecture fixes**

- **Decision:** The exact ledger location, record format, and pricing table are implementation details of the shared cost helper. The architecture fixes only that per-feature cost is aggregated across the three main skills, stored in user scope, reported in EUR with a token breakdown, and surfaced in the PR.
- **Why:** The helper can change them without re-deciding anything here.
- **Source:** PAF design choice; no external source.

---

## 6. Project instructions as the single source of project context

**Single source of project context**

- **Decision:** The project's **instructions file** — `CLAUDE.md` or `AGENTS.md`, whichever Claude Code loads for the project — is the single source of project-specific context; this document calls it "the project instructions". PAF is tool-agnostic here: a project that keeps its context in an `AGENTS.md` shared with other coding agents needs no `CLAUDE.md`, and nothing in a skill or agent may assume one filename.
- **Why:** The file is **loaded automatically into every agent** (see "Auto-loading is native and not optional"), so there is no manual injection. Claude Code reads `AGENTS.md` as the project instructions when no `CLAUDE.md`, `.claude/CLAUDE.md`, or `CLAUDE.local.md` exists in the working directory or above it; when one does, by default only the `CLAUDE.md` files load, unless the `CLAUDE.md` imports `@AGENTS.md` or the **Project instructions** setting is `claude-md-and-agents-md`.
- **Source:** (6) (8)
- **Accepted risk:** Reading `AGENTS.md` directly needs Claude Code v2.1.277 or later; earlier versions, and sessions that disabled the built-in plugin, read `CLAUDE.md` only.

**Auto-loading is native and not optional**

- **Decision:** Skills never manually inject project-instruction sections into agents.
- **Why:** Every custom subagent loads the same instruction hierarchy the main conversation loads (user `~/.claude/CLAUDE.md`, project `CLAUDE.md`/`.claude/CLAUDE.md`, project rules, `CLAUDE.local.md`, managed policy, and any `AGENTS.md` loaded as project instructions). Only the built-in `Explore` and `Plan` agents skip it, and a custom agent whose frontmatter sets `omitClaudeMd: true`; no PAF agent sets it. A headless `claude -p --agent` session loads it through the normal message flow(2) (verified, §2, Headless agent runs).
- **Source:** (6) (8)

**It depends on launch location, not agent config**

- **Decision:** PAF keeps project context in the **root** instructions file and does not rely on subdirectory instruction files.
- **Why:** The hierarchy is resolved by walking up from the working directory, so the project-root instructions file reaches every agent as long as Claude Code is launched from within the project (the normal case); subdirectory instruction files load on demand, not at launch.
- **Source:** (8)

**No duplication**

- **Decision:** A value that exists in the project instructions is never repeated in an agent prompt or skill file. The project instructions hold the project-specific context; agent prompts hold only factory-level role, tool scope, and output-contract instructions.
- **Why:** The project instructions already reach every agent natively (see "Auto-loading is native and not optional"); a repeat would be a second statement that can drift.
- **Source:** PAF design choice; no external source.

**Verification**

- **Decision:** The `InstructionsLoaded` hook is the way to check which instruction files reached each agent, rather than assuming it.
- **Why:** It logs exactly which instruction files reached each agent, so a missing file is seen, not inferred.
- **Source:** (7) (8)
- **Accepted risk:** It does **not** fire for an `AGENTS.md` read directly through the Project instructions setting — only for one a `CLAUDE.md` imports or symlinks to — so it cannot confirm an `AGENTS.md`-only project.

**Feature-branch naming is PAF's, not the project's**

- **Decision:** Every feature branch is `feature/<issue-number>-<short-description>`, fixed by the factory and not part of the project instructions. The merge strategy is not project context either: PAF opens the MR/PR but never merges it. As implemented: `skills/paf-implement-issue/SKILL.md` creates the branch and `skills/paf-check-out/SKILL.md` reads the issue number back out of it.
- **Why:** `check-out` reads the issue number back out of the branch to find the issue and the cost ledger, so the pattern must be the factory's; merging is the developer's.
- **Source:** PAF design choice; no external source.

**Strict sourcing — no cross-project bleed**

- **Decision:** Project-specific values come **only** from *this* project's instructions and repository. Skills never substitute a value — especially a filename or command — from the operator's memory, another project, or a prior session. If a value a step needs is not defined here, the skill **STOPs and asks the developer** rather than inventing or borrowing one. Each skill states this guardrail inline in its own `Input` section (a deliberate runtime copy), and its verification / pre-merge steps STOP when no command is defined.
- **Why:** Auto-recalled memories are unrelated background and may name files that do not exist in the current repo.
- **Source:** PAF design choice; no external source.

---

## Sources

Decisions are grounded in the official Claude Code documentation or an established standard or practice. Inline citations above use these numbers:

1. Subagents — Choose a model. https://code.claude.com/docs/en/sub-agents#choose-a-model
2. Subagents — Chain subagents / What loads at startup / Available tools (`AskUserQuestion`, `EnterPlanMode`, and `ExitPlanMode` depend on the main conversation's UI/session state and are unavailable to subagents even when listed in `tools` — `ExitPlanMode` unless the subagent's `permissionMode` is `plan`) / Spawn nested subagents (a subagent may spawn subagents up to depth 5, as of v2.1.172). https://code.claude.com/docs/en/sub-agents#chain-subagents
3. Subagents — Invoke subagents explicitly. https://code.claude.com/docs/en/sub-agents#invoke-subagents-explicitly
4. Subagents — Control subagent capabilities. https://code.claude.com/docs/en/sub-agents#control-subagent-capabilities
5. Subagents — Supported frontmatter fields (`name` is received by hooks as `agent_type`). https://code.claude.com/docs/en/sub-agents#supported-frontmatter-fields
6. Subagents — What loads at startup. https://code.claude.com/docs/en/sub-agents#what-loads-at-startup
7. Hooks — `PreToolUse` input schema and `agent_type`, common input fields (`cwd`, `session_id`, `transcript_path`), `permissionDecision` values (`ask` forces a prompt even in auto mode), exit codes, environment variables (`CLAUDE_PROJECT_DIR`), `InstructionsLoaded`. https://code.claude.com/docs/en/hooks
8. Memory — How CLAUDE.md files load / AGENTS.md (when it is read, precedence, version floor, `InstructionsLoaded` difference). https://code.claude.com/docs/en/memory
9. Manage costs effectively. https://code.claude.com/docs/en/costs
10. Model ids and versions — the id grammar `claude-{name}-{major}[-{minor}]` (4.6 and later) and `claude-{name}-{major}-{minor}-{YYYYMMDD}` (before it), which is what makes a trailing 8-digit segment a snapshot date rather than a version. https://platform.claude.com/docs/en/about-claude/models/model-ids-and-versions
11. Permissions — Permission system (read-only tools need no approval within the working directory and additional directories) / Working directories. https://code.claude.com/docs/en/permissions#working-directories
12. Tools reference — Read, Grep, and Glob behavior (they prompt outside the working directories), large tool results saved to the session directory for Claude to read back, and Bash "Foreground commands that move to the background" (a foreground command that reaches its timeout is moved to the background, not stopped). https://code.claude.com/docs/en/tools-reference
13. Pricing — model pricing table, prompt-caching multipliers, and long context (prompt-length) pricing. https://platform.claude.com/docs/en/about-claude/pricing
14. Prompting best practices — Optimize parallel tool calling. https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices#optimize-parallel-tool-calling
15. Permission modes — Protected paths (`.claude` among them; writes never auto-approved outside `bypassPermissions`) and critical paths. https://code.claude.com/docs/en/permission-modes#protected-paths
16. Permissions — Redirections (`>`/`>>`/`<` targets are checked like direct writes/reads against the working directories) and Extend permissions with hooks (a `PreToolUse` `allow` skips the prompt; deny and ask rules still apply). https://code.claude.com/docs/en/permissions#redirections
17. Skills — available string substitutions (`${CLAUDE_SESSION_ID}`, `${CLAUDE_SKILL_DIR}`, …; substituted in skill content and `allowed-tools` Bash rules; no scratchpad path), supporting files referenced from `SKILL.md` and loaded only when used, `disable-model-invocation: true` (only the user can invoke the skill; Claude cannot load it through the Skill tool), the frontmatter `hooks` field, and managed settings (under `strictPluginOnlyCustomization` with `hooks`, a personal skill declaring `hooks` loses its `allowed-tools` pre-approval). https://code.claude.com/docs/en/skills
18. Python standard library — `tempfile.mkdtemp` (secure, creator-only temporary directory on every platform). https://docs.python.org/3/library/tempfile.html#tempfile.mkdtemp
19. CommonMark Spec 0.31.2 — Fenced code blocks (an unclosed fence runs to the end of the containing block or document). https://spec.commonmark.org/0.31.2/#fenced-code-blocks
20. Agent SDK — Handle approvals and user input, Limitations (each `AskUserQuestion` call supports 1–4 questions with 2–4 options each). https://code.claude.com/docs/en/agent-sdk/user-input#limitations
21. Hooks — Hooks in skills and agents (skill hooks stay registered for the rest of the session; subagent hooks run only while that subagent runs; same format as settings hooks), a skill's copy of a handler stays separate from identical settings handlers, shell-form commands run via `sh -c`, which expands variables, and `strictPluginOnlyCustomization` (a personal skill keeps no frontmatter hooks under it). https://code.claude.com/docs/en/hooks#hooks-in-skills-and-agents
22. Subagents — Hooks in subagent frontmatter (hooks of user-level `~/.claude/agents/` and `--agents` subagents run without workspace trust; a project subagent's need it, and a `-p` session does not count) and the scope priority for agents sharing a name. https://code.claude.com/docs/en/sub-agents
23. Michael Nygard, "Documenting Architecture Decisions", 2011 — the Architecture Decision Record practice (title, context, decision, status, consequences), adapted here into Decision, Why, Source, and Accepted risk. https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions
24. Git — Environment variables (`GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, `GIT_ALTERNATE_OBJECT_DIRECTORIES`). https://git-scm.com/docs/git#_environment_variables
25. git-clone — `--shared` (objects reached through alternates; the warning that pruning the source repository can corrupt a repository that depends on it). https://git-scm.com/docs/git-clone#Documentation/git-clone.txt---shared
26. git-rev-parse — `--git-dir`, `--git-common-dir`, `--show-toplevel`, and `--path-format=absolute` (the printed paths are absolute and canonical). https://git-scm.com/docs/git-rev-parse
27. git-worktree — Details (within a linked worktree `$GIT_DIR` points to its private directory and `$GIT_COMMON_DIR` back to the main worktree's `$GIT_DIR`). https://git-scm.com/docs/git-worktree#_details
28. git-switch — `--ignore-other-worktrees` (`git switch` refuses when the wanted branch is already checked out by another worktree). https://git-scm.com/docs/git-switch
29. Tools reference — `SubagentHandback` (delivers a subagent's final report to the conversation that receives its result; provided only in auto mode, to subagents the Agent tool runs locally other than forks). https://code.claude.com/docs/en/tools-reference
30. Run Claude Code programmatically (headless) — `claude -p`, `--output-format json`, the permission mode of `-p` runs, `--permission-prompts none` and `permission_denials`, auto-approving tools with `--allowedTools`, and stopping a run with SIGTERM (no result is recorded). https://code.claude.com/docs/en/headless
31. Environment variables — `BASH_MAX_TIMEOUT_MS`, `BASH_DEFAULT_TIMEOUT_MS`, `CLAUDECODE` and `CLAUDE_CODE_CHILD_SESSION` (set in Bash subprocesses), and persisted `claude -p` sessions. https://code.claude.com/docs/en/env-vars
32. CLI reference — `claude auth status` (exits 0 when signed in, 1 when not), `--agent`, `--session-id`, `--permission-mode`, `--permission-prompts`, `--allowedTools`, `--append-system-prompt`. https://code.claude.com/docs/en/cli-reference
33. Bill Wake, "INVEST in Good Stories, and SMART Tasks", 2003 — Negotiable: a good story is not an explicit contract for features; its details are co-created during development. https://xp123.com/articles/invest-in-good-stories-and-smart-tasks/
34. GitLab — GitLab.com settings, Alternative SSH port (`altssh.gitlab.com`, port 443). https://docs.gitlab.com/user/gitlab_com/#alternative-ssh-port
35. GitHub — Using SSH over the HTTPS port (`ssh.github.com`, port 443). https://docs.github.com/en/authentication/troubleshooting-ssh/using-ssh-over-the-https-port
36. GitLab CLI — `glab issue create` (`-R, --repo`: OWNER/REPO, GROUP/NAMESPACE/REPO, the full URL or Git URL; `--template` loads from the local repository only). https://docs.gitlab.com/cli/issue/create/
37. GitLab CLI source, tag v1.97.0 — `internal/commands/mr/create/mr_create.go` (always resolves the git remotes), `internal/cmdutils/remote_resolver.go` (drops remotes whose host glab does not know), `internal/commands/api/api.go` (`--hostname` skips the remotes), `internal/commands/api/http.go` (`-f` array conversion in a POST body). https://gitlab.com/gitlab-org/cli/-/tree/v1.97.0
38. GitLab REST API — Create MR (`iid`, `web_url` in the response). https://docs.gitlab.com/api/merge_requests/#create-mr
39. GitLab REST API — Namespaced paths (URL-encode the project path, `/` as `%2F`). https://docs.gitlab.com/api/rest/#namespaced-paths
40. GitLab CLI — `glab api` (`--hostname`, `--input`, `-f`/`-F`). https://docs.gitlab.com/cli/api/
41. GitHub Docs — Organizing information with collapsed sections (Markdown inside `<details>` is rendered; the block is collapsed unless it carries `open`). https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/organizing-information-with-collapsed-sections
42. GitLab Flavored Markdown — Collapsible section (`details` and `summary` are allowed; Markdown inside needs a blank line before and after it). https://docs.gitlab.com/user/markdown/#collapsible-section
43. GitHub CLI — `gh issue edit` (`-b, --body`: set the new body; `-F, --body-file`, `-` reads standard input). https://cli.github.com/manual/gh_issue_edit
44. GitLab CLI — `glab issue update` (`-d, --description`; `-R, --repo`). https://docs.gitlab.com/cli/issue/update/
45. GitLab REST API — Issues (the issue object's `description`; `null` when the issue has none). https://docs.gitlab.com/api/issues/
46. GitHub CLI — `gh issue view` (`--json` fields, `body` among them). https://cli.github.com/manual/gh_issue_view
47. GitLab — Work items, View all work items (URLs that contain `/issues/:iid` redirect to `/work_items/:iid`; generally available in GitLab 18.10, feature flag `work_item_planning_view` removed). https://docs.gitlab.com/user/work_items/
48. GitLab REST API — Epics (deprecated): `POST /groups/:id/epics` (`id`: group ID or URL-encoded path; `iid` and `web_url` in the response), `GET /groups/:id/epics`, "If epics feature is not available a `403` status code is returned", Tier Premium/Ultimate, deprecated in GitLab 17.0 and planned for removal in API v5. https://docs.gitlab.com/api/epics
49. GitLab REST API — Namespaces: `GET /namespaces/:id` (`id`: ID or URL-encoded path; `kind`: `user` or `group`). https://docs.gitlab.com/api/namespaces
50. GitLab REST API — Pagination (`per_page`). https://docs.gitlab.com/api/rest/#offset-based-pagination
51. GitLab CLI source, tag v1.97.0 — `internal/commands/api/api.go` (`--include` prints `resp.Proto resp.Status` first on stdout; a status above 299 still prints the body and returns an error). https://gitlab.com/gitlab-org/cli/-/blob/v1.97.0/internal/commands/api/api.go
52. GitLab CLI — `glab work-items create` (`--type epic --group`, EXPERIMENTAL). https://docs.gitlab.com/cli/work-items/create/
53. GitLab — Migrate epic APIs to work items (`workItemCreate`; Epics REST API superseded by the Work Items API from GitLab 18.1). https://docs.gitlab.com/api/graphql/epic_work_items_api_migration_guide/
54. Agent Skills — Best practices: keep references one level deep from `SKILL.md` (Claude may only partially read files referenced from other referenced files); give reference files over 100 lines a table of contents. https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
55. GitLab REST API — Epic Issues (deprecated): `POST /groups/:id/epics/:epic_iid/issues/:issue_id` (the example's `issue_id` is the issue's global `id`), `GET /groups/:id/epics/:epic_iid/issues`, rate limit of 300 child items a minute per user with `429 Too Many Requests` behind the `work_item_hierarchy_add_children_limits` flag (disabled by default), deprecated in GitLab 17.0 and planned for removal in API v5. https://docs.gitlab.com/api/epic_issues
56. GitLab REST API — Issues, single project issue: `GET /projects/:id/issues/:issue_iid` (the response holds both the global `id` and the `iid`). https://docs.gitlab.com/api/issues/#single-project-issue
57. GitHub REST API — Sub-issues: `POST /repos/{owner}/{repo}/issues/{issue_number}/sub_issues` (`sub_issue_id`, integer: the id of the sub-issue; `201` on success), `GET …/sub_issues` (`per_page`). Issues: every pull request is an issue, identified by the `pull_request` key. https://docs.github.com/en/rest/issues/sub-issues
58. GitHub CLI — `gh api` (`-F/--field` converts integers to JSON numbers; `{owner}`/`{repo}` placeholders are filled from the current directory's repository). https://cli.github.com/manual/gh_api
59. GitHub Changelog, 2026-06-10 — Manage sub-issues, types and dependencies from GitHub CLI (`--parent` in GitHub CLI 2.94.0). https://github.blog/changelog/2026-06-10-manage-sub-issues-types-and-dependencies-from-github-cli/
60. CommonMark Spec 0.31.2 — §6.6 Hard line breaks (a backslash at the end of a line is a hard break; so are two or more trailing spaces) and §6.7 Soft line breaks (any other line ending inside a paragraph is a soft break, rendered as a space or line ending). https://spec.commonmark.org/0.31.2/#hard-line-breaks
61. GitHub Docs — Autolinked references and URLs (`#26` in an issue or pull request links to the issue or pull request with that number). https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/autolinked-references-and-urls
62. GitLab Flavored Markdown — GitLab-specific references (`#123` references an issue). https://docs.gitlab.com/user/markdown/#gitlab-specific-references
63. GitHub Docs — Checking out pull requests locally (`git fetch origin pull/ID/head:BRANCH_NAME`; the `refs/pull/` namespace is read-only). https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/checking-out-pull-requests-locally
64. GitLab — Merge request troubleshooting, check out merge requests locally (`refs/merge-requests/:iid/head`; works even when the source project is a fork, private forks included). https://docs.gitlab.com/user/project/merge_requests/merge_request_troubleshooting/
65. git-switch — `-C <new-branch>` (creates the branch, or resets it to the start point when it already exists). https://git-scm.com/docs/git-switch
66. GitHub Docs — Linking a pull request to an issue (closing keywords link only when the pull request targets the default branch). https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/linking-a-pull-request-to-an-issue
67. GitLab REST API — Merge requests: get a single MR (`target_branch`, `description`, `diff_refs` with `base_sha`, `start_sha`, `head_sha`), `GET /projects/:id/merge_requests/:merge_request_iid/closes_issues`. https://docs.gitlab.com/api/merge_requests/
68. git-merge-base — finds the best common ancestor of two commits. https://git-scm.com/docs/git-merge-base
69. GitHub GraphQL API — `PullRequestReviewThread` (`isResolved`, `path`, `line`, `originalLine`, `comments`) and `PullRequest.reviewThreads`. https://docs.github.com/en/graphql/reference/objects#pullrequestreviewthread
70. GitLab REST API — Discussions, merge request discussions (`GET /projects/:id/merge_requests/:merge_request_iid/discussions`; per note `resolvable`, `resolved`, `system`, `position`). https://docs.gitlab.com/api/discussions/
71. GitHub REST API — Pull request reviews, create a review (`event`: `APPROVE`, `REQUEST_CHANGES`, `COMMENT`; `body` required for `REQUEST_CHANGES` and `COMMENT`; `comments[]` with `path`, `line`, `side`, `body`). https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request
72. GitLab REST API — Draft notes (`POST …/draft_notes` with `note` and `position`; `POST …/draft_notes/bulk_publish` with `ids`, `note` and `reviewer_state` `requested_changes` or `reviewed`, which records no formal approval and falls back to `reviewed` when the user cannot request changes). https://docs.gitlab.com/api/draft_notes/
73. GitLab REST API — Notes, create a merge request note (`POST /projects/:id/merge_requests/:merge_request_iid/notes`, `body`). https://docs.gitlab.com/api/notes/
74. GitHub REST API — Pull request review comments, create a review comment (`commit_id`, `path` and `body` required; `subject_type` `line` or `file`; `line` required unless `subject_type: file`; `start_line` and `start_side` for a multi-line comment; `side` `RIGHT` for added lines; may hit secondary rate limiting). https://docs.github.com/en/rest/pulls/comments#create-a-review-comment-for-a-pull-request
75. GitHub REST API — Issue comments, create an issue comment (a pull request is an issue; `body`). https://docs.github.com/en/rest/issues/comments#create-an-issue-comment
76. GitLab REST API — Discussions, create a new thread in the merge request diff (`position[line_range]` for a multi-line diff note, start and end with `line_code`, `type`, `old_line` and `new_line`; line code `<SHA>_<old>_<new>`, SHA being the SHA1 of the filename). https://docs.gitlab.com/api/discussions/
77. GitHub GraphQL API — `PullRequest.comments`, the pull request's plain comments (`CommentConnection`: `first`/`last`, `nodes` with `author` and `body`). https://docs.github.com/en/graphql/reference/objects#pullrequest
78. GitHub CLI — `gh issue create` (`-R, --repo <[HOST/]OWNER/REPO>`; `-F, --body-file`, `-` reads standard input; prints the new issue's URL). https://cli.github.com/manual/gh_issue_create
79. GitHub REST API — Issues, create an issue ("Any user with pull access to a repository can create an issue"; labels, milestone, assignees and type can be set only with push access and are silently dropped otherwise). https://docs.github.com/en/rest/issues/issues#create-an-issue
80. GitHub CLI — `gh auth status` (exits 1 when an account has authentication issues). https://cli.github.com/manual/gh_auth_status
