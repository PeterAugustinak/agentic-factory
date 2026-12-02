# upgrade-issue-to-paf

Human-facing documentation for the `upgrade-issue-to-paf` skill. The operational definition is [`skills/paf-upgrade-issue-to-paf/SKILL.md`](../../skills/paf-upgrade-issue-to-paf/SKILL.md); this file is not loaded by Claude at run time.

## Purpose

Bring an existing issue — for example one a colleague wrote by hand — up to PAF quality before you implement it, without writing a new issue or rewriting the author's text. The skill appends PAF content after the author's untouched description, so `/paf:implement-issue` receives a proper PAF issue: it skips its own validation and starts from the implementation context. `upgrade-issue-to-paf` is a **helper skill**: you invoke it yourself, outside the feature pipeline.

## How to invoke

```
/paf:upgrade-issue-to-paf <issue-number>
```

The argument must be a plain issue number. Then run `/paf:implement-issue <issue-number>` as usual.

## What it appends

The author's description is never rewritten, reworded or reordered. After it, separated by a blank line, the skill appends:

- **`## Acceptance criteria`** — a visible `- [ ]` checklist, **only when the issue has none**. The skill recognises an existing acceptance-criteria section by what it says, whatever its heading — the same rule `/paf:implement-issue` uses. When the author wrote criteria, they stay the spec unchanged: the skill never edits, extends or asks about them.
- **`## For implementation agent`** — always: the technical context (Context, Decisions, Open decisions, Constraints, Scope of changes, Pitfalls, References), collapsed in a `Technical details` block, in the same format `/paf:create-issue` writes.

## How it works

1. **Read.** The skill fetches the issue. If it already contains the `## For implementation agent` line, it stops and changes nothing. It then checks whether the author wrote acceptance criteria.
2. **Draft.** `issue-writer` drafts only the appended sections, from the author's issue, which it is told never to restate or reword.
3. **Validate.** `issue-validator` checks the upgraded issue as it will read — facts against official docs and the repository, and completeness.
4. **Resolve.** Each finding goes to one place, as in `/paf:create-issue`, but the author's text is never edited:
   - a wrong fact in the appended text is fixed in place;
   - a wrong fact in the author's text becomes a correction line in the agent section's Context;
   - a crucial gap in the author's acceptance criteria, Goal or scope is recorded under Open decisions, for `/paf:implement-issue` to settle — you are not asked;
   - a crucial gap in criteria the skill drafted is asked, in one question phase, followed by one redraft and a check of only what changed. After at most two such rounds with something still open, the skill stops, writes nothing, and prints the open choices and the last draft.
5. **Write.** `paf-vcs edit-issue <n> --append` reads the issue's current description from GitHub or GitLab and writes it back unchanged, followed by the appended sections. Neither CLI can append, so the whole description is replaced — but by the adapter, never by Claude retyping it.
6. **Cost.** The run's cost is printed and added to the issue's cost ledger, which `/paf:check-out` totals into the MR/PR.

## Agents used

| Agent | Step | Role |
|-------|------|------|
| [`issue-writer`](../../agents/issue-writer.md) | 2 (and each redraft) | Drafts the appended sections only. |
| [`issue-validator`](../../agents/issue-validator.md) | 3 (and each delta check) | Checks facts and completeness of the upgraded issue. |

## Human interception points

- **Questions** — only about acceptance criteria the skill drafted itself, with `AskUserQuestion`. A run on an issue that already has criteria asks nothing.
- There is no approval gate before writing: passing validation is the authorization. You review the upgraded issue on GitHub or GitLab.

## Orchestration

```text
/paf:upgrade-issue-to-paf <n>
     |
     v
  [skill] mark cost, paf-vcs view-issue <n>
     |        --agent section already there--> stop, nothing changed
     |        (author's acceptance criteria? decides whether criteria are drafted)
     v
  [agent] issue-writer       -> appendix (criteria if none, agent section)
     |
     v
  [agent] issue-validator    -> findings on the upgraded issue
     |
     v
  [skill] route findings ---- ask? (drafted criteria only) --> [human] answers
     |                                                         -> redraft + delta check
     |                                                         (max 2; then stop, write nothing)
     v
  [skill] paf-vcs edit-issue <n> --append   (original description + appendix)
     |
     v
  [skill] report cost
```

Legend: `[skill]` = work the skill does itself in the main thread; `[agent]` = a subagent; `[human]` = you. The diagram reads top to bottom.

## Cost reporting

The run reports its cost like the main skills: it is priced from its start mark onward and recorded in the issue's ledger, so `/paf:check-out` includes it in the feature's total. A run that stops is recovered into the same ledger. How it is priced: [`paf-report-cost.py`](../../skills/paf-shared/paf-report-cost.py); design rationale: [`architecture.md` §5, Cost reporting](../architecture.md#cost-reporting) and **Append-only upgrade of an existing issue**.

## Related files

- [`skills/paf-upgrade-issue-to-paf/SKILL.md`](../../skills/paf-upgrade-issue-to-paf/SKILL.md): the skill.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `edit-issue --append` verb.
- [`scripts/install.sh`](../../scripts/install.sh): lists it under Helper skills.
