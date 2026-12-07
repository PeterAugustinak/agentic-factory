# create-issues-from-epic

Human-facing documentation for the `create-issues-from-epic` skill. The operational definition is [`skills/paf-create-issues-from-epic/SKILL.md`](../../skills/paf-create-issues-from-epic/SKILL.md); this file is not loaded by Claude at run time.

## Purpose

Turn an epic posted by `/paf:create-epic` into real issues in one run. Every entry of the epic's `## Planned issues` list becomes one issue, and each issue is attached to the epic. `create-issues-from-epic` is a **helper skill**: you invoke it yourself, outside the feature pipeline. The issues it posts are ordinary PAF issues, ready for `/paf:implement-issue`.

The epic's list **is the split**: you confirmed it when the epic was created, so the skill never re-splits it and never asks you to confirm it again. It always creates all the issues at once, so each issue is drafted knowing what the earlier ones do.

## How to invoke

```
/paf:create-issues-from-epic <epic-number>
```

The number is the epic's number on GitLab, or the epic issue's number on GitHub. The epic is the main input. Run in the same session as the epic's discussion, the conversation also supplies the issue-specific technical decisions the epic leaves out; the epic wins where they disagree.

## How it works

1. **Check the input.** The argument must be a plain number; otherwise the skill stops.
2. **Read the epic.** `paf-vcs view-epic` reads the epic — a group epic of the project's group on GitLab, an issue on GitHub (a pull request is refused) — and says whether any issue is already attached to it. The skill stops, posting nothing, when the epic cannot be read, when it already has attached issues (a run created them before; create any missing one with `/paf:create-issue`), or when it is not in the format `/paf:create-epic` posts: a `## Planned issues` list of `<n>. **<topic>** — <description>` entries, each `Depends on:` — on its own line or at the end of the entry's description — listing plain numbers of earlier entries.
3. **Draft, validate, resolve and post.** The skill runs the issue core it shares with `/paf:create-issue` ([`issue-core.md`](../../skills/paf-shared/issue-core.md)), with one part per list entry, in the list's order. Each part is drafted from the epic's Problem, Goal, Approach, Core technical decisions and Sources, its own entry, the earlier entries with their drafts, and the issue-specific decisions the conversation settles when it holds the epic's discussion. Decisions neither the epic nor the conversation settles go through the core: crucial ones to the question phase, others to Open decisions. Validation, the single question phase for crucial decisions, and posting are the core's, exactly as in a `/paf:create-issue` split run. The issues are posted in the list's order; an entry's `Depends on:` numbers become `Depends on #N` lines pointing at the issues posted for those entries, and an entry without one gets `Related to #N` lines.
4. **Attach.** `paf-vcs add-to-epic` attaches each posted issue to the epic: a child issue on GitLab, a sub-issue on GitHub. A failed attach leaves the issue posted and the run goes on; it is listed at the end so you can attach it by hand.
5. **Report.** The issue URLs, any `Not attached:` line, then the run's cost.

## Agents used

| Agent | Step | Role |
|-------|------|------|
| [`issue-writer`](../../agents/issue-writer.md) | 3 | Drafts each issue (and redrafts it after a question phase), through the issue core. |
| [`issue-validator`](../../agents/issue-validator.md) | 3 | Checks each draft's facts and completeness against documentation and the repository, through the issue core. |

## Human interception points

- **No split confirmation** — the epic's list was confirmed when the epic was created.
- **The core's question phase** — only a crucial decision (one that changes an issue's Goal or acceptance criteria) is put to you, with `AskUserQuestion`, once for all issues; see [`create-issue.md`](create-issue.md).
- A stop (a bad number, an epic that cannot be used, a failure in the core) ends the run with a message. Settle it and re-run.

## Orchestration

```text
/paf:create-issues-from-epic <epic-number>
     |
     v
  [skill] mark cost; plain number? --no--> stop
     |
     v
  [skill] paf-vcs view-epic --unreadable / has issues / not an epic--> stop, nothing posted
     |
     v
  [skill+agents] issue core, one part per list entry, in list order:
     |   issue-writer (each part knows the earlier ones) -> issue-validator
     |   -> resolve findings (crucial ones asked once) -> post in list order
     v
  [skill] paf-vcs add-to-epic, per posted issue --failure--> keep going, list it
     |
     v
  [skill] print URLs and failed attaches; report cost
```

Legend: `[skill]` = work the skill does itself in the main thread; `[agent]`/`[skill+agents]` = subagents invoked by the skill; the diagram reads top to bottom.

## Cost reporting

The run reports its cost like any skill that invokes agents, priced from its start mark onward. As in a `/paf:create-issue` split run, the cost is split into equal shares across the posted issues' ledgers, so each issue's later `/paf:check-out` totals its share. How it is priced: [`paf-report-cost.py`](../../skills/paf-shared/paf-report-cost.py); design rationale: [`architecture.md` §5, Cost reporting](../architecture.md#cost-reporting).

## Related files

- [`skills/paf-create-issues-from-epic/SKILL.md`](../../skills/paf-create-issues-from-epic/SKILL.md): the skill.
- [`skills/paf-shared/issue-core.md`](../../skills/paf-shared/issue-core.md): the shared draft, validate, resolve and post steps.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `view-epic` and `add-to-epic` verbs.
- [`scripts/install.sh`](../../scripts/install.sh): lists it under Helper skills.
