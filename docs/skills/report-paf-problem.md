# report-paf-problem

Human-facing documentation for the `report-paf-problem` skill. The operational definition is [`skills/paf-report-paf-problem/SKILL.md`](../../skills/paf-report-paf-problem/SKILL.md). This file explains how the skill works and is not loaded by Claude at run time.

## Purpose

Tell the PAF maintainer about a bug in PAF, or an idea for it, without leaving your work. You run it in whatever project you hit the problem in, and the skill files the report as a new issue in the PAF repository on GitHub. `report-paf-problem` is a **helper skill**: you invoke it yourself, it sits outside the feature pipeline, it invokes no agents, and it reports no cost.

## How to invoke

```
/paf:report-paf-problem [description]
```

The description is optional. Without it, the skill works from the conversation alone — so invoke it in the session where the problem happened, while the details are still there.

## How it works

`report-paf-problem` runs entirely in the main thread and asks you nothing.

1. **Find what to report.** From the conversation and your description, the skill works out the PAF problem or idea. If there is none, it stops with `Nothing to report: …` and posts nothing.
2. **Decide the type.** A **bug** when PAF failed or behaved other than its documentation says; a **suggestion** otherwise.
3. **Draft.** A short title and a body: what happened and what was expected (a bug) or the suggestion and why (a suggestion), where in PAF it happened (skill, agent, hook or script, and the step), and any error text.
4. **Post.** `paf-vcs report-paf-problem` posts the issue straight away — no preview, no confirmation.
5. **Report.** It prints `Reported to the PAF repository: <URL>`.

## Agents used

`report-paf-problem` calls no agents.

## Orchestration

```text
/paf:report-paf-problem [description]
     |
     v
  [skill] find the PAF problem or idea   --none--> "Nothing to report: ...", stop
     |
     v
  [skill] decide bug or suggestion, draft title and body (no project details)
     |
     v
  [skill] paf-vcs report-paf-problem     --fail--> print error, "Nothing was reported.", stop
     |
     v
  print "Reported to the PAF repository: <URL>"
```

Legend: `[skill]` = work the skill does itself in the main thread. The diagram reads top to bottom.

## What the report holds

- **Title** prefixed `Bug: ` or `Suggestion: `. No labels are set.
- **Body** with every detail from the conversation needed to evaluate it, followed by `PAF version: <v>` — the version in your installed `VERSION` file (`~/.claude/paf/VERSION`, or under `CLAUDE_CONFIG_DIR` when set), or `unknown` when there is none.
- **Nothing about your project.** No repository or group name, host, path, branch, project issue numbers, file names, code or business details. Error text keeps its wording with those parts replaced by placeholders such as `<path>` or `<repo>`. Credentials and secrets (tokens, keys, passwords, URL credentials, authorization headers, connection strings, environment-variable values) are replaced by `<secret>`. Only the provider kind (GitHub or GitLab) and PAF's own names may appear.

The PAF repository is public, and the report is posted without a preview, so it is filed exactly as drafted.

## Requirements

- The GitHub CLI `gh`, installed and signed in (`gh auth login`). GitHub requires an authenticated account to create an issue. The report always goes to the PAF repository on GitHub, whatever your project's `origin` remote is — a GitLab project or no remote at all works the same.
- If `gh` is missing or not signed in, the skill stops with the error and posts nothing.

## Cost

`report-paf-problem` does not report cost. Helper skills that invoke no agents are on the exemption list in [`architecture.md` §5](../architecture.md#cost-reporting): their cost is near zero.

## Related files

- [`skills/paf-report-paf-problem/SKILL.md`](../../skills/paf-report-paf-problem/SKILL.md): the skill.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `report-paf-problem` verb.
- Design rationale: [`architecture.md` §5, Reporting a PAF problem](../architecture.md#reporting-a-paf-problem-report-paf-problem).
- The maintainer brings valid reports to PAF format with [`/paf:upgrade-issue-to-paf`](upgrade-issue-to-paf.md).
