---
name: "paf:create-issue"
description: Turn a discussed feature idea into a structured issue — or several linked issues when it should be split — validate their facts, and post them. Invoke with /paf:create-issue when you are ready to capture a feature as an issue.
disable-model-invocation: true
argument-hint: "[optional short idea]"
allowed-tools: Read, Bash(${CLAUDE_SKILL_DIR}/../paf-shared/paf-vcs *), Bash(python3 *)
hooks:
  PreToolUse:
    - matcher: "Bash|Edit|Write|MultiEdit|Read|Grep|Glob|WebSearch|WebFetch|Task"
      hooks:
        - type: command
          command: 'python3 "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/paf/PreToolUse-agent-guard.py"'
---

# create-issue

Turn a feature idea — usually one you have just been discussing — into a structured issue, validate its facts, and post it. When the topic should be several issues, the run splits it and posts all the linked issues at once. This is the first skill in the factory: its output is the issue (or issues) that `/paf:implement-issue` later builds.

You are the orchestrator running in the main thread. You invoke the `issue-writer` agent for the drafting and the `issue-validator` agent to check the draft's factual claims and completeness against authoritative docs **and this repository** *before* posting (cognitive work), and own all VCS I/O and every developer question yourself. Follow the steps in order.

The issue has two parts: a short **human part** (Problem, Goal, Approach, Acceptance criteria) and a `## For implementation agent` section holding the technical context, collapsed under that heading in a `<details>` block. That heading is the cross-skill contract `/paf:implement-issue` detects (`docs/architecture.md` §5). The issue is context, not a plan: planning belongs to `/paf:implement-issue`.

There is **no review gate**: only a **crucial** decision — one that changes the Goal or the acceptance criteria — is put to the developer, before drafting (step 1) or in the single question phase after validation (step 4 of the issue core that step 2 reads; "core step N" below means step N of that core). Every other open choice is written, undecided, into the agent section's `### Open decisions` subsection, for `/paf:implement-issue` to settle in plan mode. An open decision never stops the run and never blocks posting, so an issue with no crucial decision left to ask is posted directly. The developer reviews the posted issue at the skill boundary.

## Input

This skill runs inline in the current conversation, so **the prior discussion of the idea is already in your context** — use it as the primary input. `$ARGUMENTS` may carry a short seed if the developer invoked the skill with one, but it is optional and does not replace the conversation. Heavy exploration of the idea (e.g. via `/grill-me`) happens in the conversation *before* this skill; this skill concludes that discussion into an issue.

Project context — the repo and provider are auto-detected from the git `origin` remote (via `paf-vcs`; no project-instructions field needed); labels are optional (see core step 5) and come from the project instructions (`CLAUDE.md` or `AGENTS.md`, whichever Claude Code loaded). Do not hardcode either.

**Strict project-context sourcing.** Every project-specific value (repo, labels) comes **only** from *this* project's instructions and repository. Never substitute one — especially a filename or command — from your memory, another project, or a prior session; recalled memories are unrelated background and may name things that do not exist here. If a value a step needs is not defined in this project, **STOP and ask the developer** — do not invent or borrow one. Labels are the exception to the STOP (see core step 5).

## Steps

**1. Clarity and decision gate (skill + human).**
First, mark this invocation's start so the cost step (step 3) prices only this run, not the whole session:

```
python3 "${CLAUDE_SKILL_DIR}/../paf-shared/paf-report-cost.py" mark --session "${CLAUDE_SESSION_ID}" --skill create-issue
```

Then run the **split triage**: judge, from the conversation, whether the topic should be **several issues**. The rule is INVEST (Bill Wake, "INVEST in Good Stories, and SMART Tasks", 2003): each issue should be Independent, Valuable, Small and Testable on its own. Split when the acceptance criteria fall into groups that can each be delivered and tested alone; keep one issue when they only make sense together. A layer split (e.g. backend models and admin) is allowed when that layer has value and is testable on its own. Never split into parts that do not work alone. The number of parts is not capped: the rule decides it and the developer confirms it.

- **No split** → say nothing about the triage and continue below with one issue, exactly as without it.
- **Split** → show the proposal in exactly this format, and nothing else:

  ```
  Why split: <1-2 sentences>

  - <part 1>: <one sentence>
  - <part 2>: <one sentence>
  ```

  A split is a crucial decision — it changes how many issues are posted and their scope — so it is always asked: ask with `AskUserQuestion`, options `Split as shown` and `Keep as one issue`; the developer types their own changes through its free-text option. Each time they do, revise the split, show it again in the same format, and ask again — with no limit — until they choose `Split as shown` or `Keep as one issue`.
  - **`Keep as one issue`** → continue below with one issue.
  - **`Split as shown`** → this is a **split run**: every following step runs for each part, with the split-run rule each step states.

Then assess whether the idea (from the conversation and/or `$ARGUMENTS`) is specified enough to write a good issue: a clear problem, an intended outcome, and at least rough acceptance criteria. If it is thin or ambiguous, ask the developer a few **targeted** clarifying questions and wait for answers — do **not** draft yet. This is a lightweight gate, not a full elicitation.

Then list every **decision** the issue needs that the discussion has not settled, and sort each into one of two kinds:
- **Crucial** — it changes the Goal or the acceptance criteria: what the developer would observe or check when the work is done, or what is in or out of scope. Ask about all of them in a single `AskUserQuestion`.
- **Non-crucial** — every reasonable answer still meets the acceptance criteria: how to build it, a default, edge-case behaviour within the stated scope, a choice between equivalent approaches, or anything that needs more context, such as the codebase. It is **not asked**: pass it to the writer as an **open decision**, for the issue's `### Open decisions`.

Never decide either kind yourself. When there is no crucial decision, ask nothing. In a split run, the crucial decisions of **all** parts go into that one question round, grouped by part.

**2. Draft, validate, resolve and post — the issue core (skill + agents).**
`Read` both `${CLAUDE_SKILL_DIR}/../paf-shared/issue-core.md` (the issue core) and `${CLAUDE_SKILL_DIR}/../paf-shared/output-contract.md` (the parsing rules it applies to every agent report), then follow the core's steps 1 to 5 and its Escalation in order, with these inputs:
- **Split run** — a split run exactly when step 1 ended in `Split as shown`.
- **Per-part input for `issue-writer`** — the clarified idea, the relevant discussion, the developer's answers, and the open decisions from step 1 (in a split run, those of that part).
- **`<paf-shared>`** — `${CLAUDE_SKILL_DIR}/../paf-shared`.
- **Re-run command** — `/paf:create-issue`.

**3. Report cost (skill).**
Run the shared cost helper:

```
python3 "${CLAUDE_SKILL_DIR}/../paf-shared/paf-report-cost.py" record \
  --session "${CLAUDE_SESSION_ID}" --skill create-issue --issue "<issue-number>"
```

It prices only this invocation's slice of the session transcript (from the step-1 mark onward), appends an entry to the per-feature cost ledger keyed by the issue number (under `~/.claude/paf/costs/`, never in the project), and prints the cost. In a split run, pass the posted issue numbers in posting order as `--issues "<n1>,<n2>,..."` in place of `--issue`: the run's cost and token counts are split into equal shares across those issues' ledgers (the remainder goes to the first, so the shares add up to the exact totals), and the printed cost block shows the run total only. Finally, reprint the issue URL for the developer — in a split run, every posted issue URL, in posting order.

## Escalation

Any stop in the core (its Escalation) stops this run, and nothing (more) is posted. In a split run whose posting fails part-way, record cost (step 3) only on the issues that were posted (`--issues` naming just those; when none was posted, nothing is recorded).
