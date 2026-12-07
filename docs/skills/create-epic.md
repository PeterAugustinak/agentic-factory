# create-epic

Human-facing documentation for the `create-epic` skill. The operational definition is [`skills/paf-create-epic/SKILL.md`](../../skills/paf-create-epic/SKILL.md); this file is not loaded by Claude at run time.

## Purpose

Capture a topic that spans a whole feature — too big for one issue — as an **epic**, after you have discussed it. The epic names the topic, records the technical decisions that bind the whole epic, and lists the future issues in implementation order, so a later `/paf:create-issue` run can take it as input. `create-epic` is a **helper skill**: you invoke it yourself, outside the feature pipeline.

An epic is never implemented itself — its issues are. It has no acceptance criteria and no `## For implementation agent` section, and the skill never creates, attaches or links any issue to it.

## How to invoke

```
/paf:create-epic [optional short topic]
```

Run it at the end of the discussion: the conversation is the main input, and the argument is only a seed.

## What it posts

- **Title** — a noun phrase naming the topic (for example `MCP solution for …`), not an imperative like an issue's.
- **Body**, in this order: `## Problem`, `## Goal`, `## Approach`, `## Core technical decisions` (only decisions that bind the whole epic — libraries, architecture, protocols and similar cross-cutting choices; a decision only one planned issue implements is left out of the epic and settled when that issue is created), `## Planned issues` (numbered, in implementation order; each a topic and 2–3 sentences, with a `Depends on: <n>, <n>` line — the plain numbers of the earlier entries it needs, on its own line — only where a part really needs another), and `## Sources`.

Where it goes:

- **GitLab** — a native group-level epic in the group that holds the origin project. Epics need a Premium or Ultimate group; when the namespace cannot host one (a Free group, or a personal namespace), the skill stops, prints the draft and posts nothing. It never falls back to a GitLab issue.
- **GitHub** — an issue, since GitHub has no epic entity. No label is applied.

## How it works

1. **Check the input.** If the conversation is too thin to draft an epic (no clear topic, problem, outcome or rough parts), the skill stops and says what is missing.
2. **Draft.** `issue-writer`, in its Epic mode, drafts the epic. The breakdown follows the INVEST rule `/paf:create-issue` uses to split: every part works and can be tested on its own.
3. **Validate.** `issue-validator`, in its Epic scope, checks only high-level facts and contradictions: that named libraries and services exist and do what the epic says, that the core decisions fit together, and that the parts do not contradict each other. There is no repository validation — that happens in each later `/paf:create-issue` run. A wrong fact with a known correct value is fixed in place; a contradiction, or a wrong fact without one, is kept for you to resolve.
4. **Check the namespace.** `paf-vcs check-epic` tells whether the epic can be posted, before you are asked anything. Only a personal namespace, or a group whose epics answer "not available", stops the run with the "epics are not available" message; any other failure (authentication, network) is reported as itself.
5. **Confirm the planned issues.** You see only the list of planned issues — plus, under it, anything you must resolve — and choose `Post as shown`, `Stop without posting`, or type changes. A change redrafts the epic, re-validates only what changed, and shows the list again, as often as you like.
6. **Post.** `paf-vcs create-epic` posts it and the skill prints the epic URL.
7. **Cost.** The run's cost is printed.

## Agents used

| Agent | Step | Role |
|-------|------|------|
| [`issue-writer`](../../agents/issue-writer.md) | 2 (and each change) | Drafts the epic in its Epic mode. |
| [`issue-validator`](../../agents/issue-validator.md) | 3 (and each change) | Checks high-level facts and contradictions in its Epic scope. |

## Human interception points

- **One breakpoint** — the planned-issues list, after validation and before posting, with `AskUserQuestion`. There is no other question phase.
- A stop (thin input, a project value that cannot be found, epics not available, a failure) ends the run with a message; it never asks you anything mid-run. Settle it and re-run `/paf:create-epic`.

## Orchestration

```text
/paf:create-epic [topic]
     |
     v
  [skill] mark cost; enough to draft? --no--> stop, say what is missing
     |
     v
  [agent] issue-writer (Epic mode)      -> draft epic
     |
     v
  [agent] issue-validator (Epic scope)  -> fix in place / to resolve / drop
     |
     v
  [skill] paf-vcs check-epic --unavailable or failure--> stop, print draft
     |
     v
  [human] planned issues (+ to resolve) --changes--> redraft + delta check, show again
     |        --stop / no answer--> stop, print draft
     v  Post as shown
  [skill] paf-vcs create-epic  -> print epic URL
     |
     v
  [skill] report cost
```

Legend: `[skill]` = work the skill does itself in the main thread; `[agent]` = a subagent; `[human]` = you. The diagram reads top to bottom.

## Cost reporting

The run reports its cost like any skill that invokes agents, priced from its start mark onward. It is not added to any feature ledger: an epic is never checked out, so `/paf:check-out` would never total or clear it. How it is priced: [`paf-report-cost.py`](../../skills/paf-shared/paf-report-cost.py); design rationale: [`architecture.md` §5, Cost reporting](../architecture.md#cost-reporting).

## Related files

- [`skills/paf-create-epic/SKILL.md`](../../skills/paf-create-epic/SKILL.md): the skill.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `check-epic` and `create-epic` verbs.
- [`scripts/install.sh`](../../scripts/install.sh): lists it under Helper skills.
