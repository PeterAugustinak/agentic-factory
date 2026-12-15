# review

Human-facing documentation for the `review` skill. The operational definition is [`skills/paf-review/SKILL.md`](../../skills/paf-review/SKILL.md). This file explains how the skill works and is not loaded by Claude at run time.

## Purpose

Give an MR/PR you review — usually someone else's — the same review PAF gives its own changes: check it out locally, run the PAF review agents on it, check it against its issue, and post the findings you keep back to the MR/PR. Re-runs after the author's fixes know the earlier review threads, so they do not repeat what was already raised. `review` is a **helper skill**: you invoke it yourself and it sits outside the feature pipeline.

## How to invoke

With a clean working tree, run:

```
/paf:review <mr-number> [issue-number]
```

The MR/PR number is mandatory. The issue number is optional: without it, the skill uses the issue the MR/PR closes when there is exactly one. Works on GitHub and GitLab, detected from the `origin` remote.

Re-run it only after the author has resolved all earlier threads: the gate lists only the new findings.

## What it posts

- **Findings kept** → one review that **requests changes** (GitHub review event `REQUEST_CHANGES`; on GitLab, draft notes published together with the reviewer state `requested_changes`). A finding on a line the MR/PR adds becomes an inline comment on that file and line; every other one goes into the review's summary comment, grouped by area. It is never an approval.
- **Nothing kept** → a success comment on the MR/PR. It is a comment only: you approve by hand.

## How it works

1. **Start.** Marks its cost, checks the arguments and the `claude` CLI, and stops without changing anything when the working tree is not clean.
2. **Read the MR/PR.** `paf-vcs view-change-request` gives the target branch and the issues the MR/PR closes — the platform's closing references, or, when it has none, the closing keywords in the description. An issue argument wins; otherwise exactly one closing issue is used; otherwise the review runs without a fulfilment check.
3. **Check out.** `paf-vcs checkout-change-request` fetches the MR/PR head — forks included — into the local branch `review/<n>` (reset when it already exists) and switches to it. The review base is the merge base of the head and the target branch. `review/<n>` stays checked out when the skill ends. It holds the MR/PR author's code, untrusted: Claude Code applies that branch's project settings (hooks included) and agents to the reviewers and to your own running session, and to your next one. Look at `.claude/` before you run this skill on an MR/PR you do not trust. The switch never overwrites an ignored local file (such as `.env`); it stops instead. Why: [`architecture.md` §5](../architecture.md#reviewing-an-existing-mrpr-review).
4. **Review input.** A helper writes one file under `~/.claude/paf/review-input/` (never in the project): the issue, the created files, the change manifest, and the MR/PR's earlier review threads — comments, replies and resolved state. Reviewers do not repeat a finding an open thread already raises, and do not re-raise one the author answered unless the answer is wrong.
5. **Review.** The five review agents run in parallel; `quality-assurer` runs with them when an issue is known. Each finding's area is the agent that raised it.
6. **Gate.** You get a numbered list of the findings — area, severity, location, one line each — and answer `post all`, `drop <numbers>` or `post none`. The MR/PR is clean only when nothing is kept.
7. **Post.** The kept findings as one review that requests changes, or the success comment.
8. **Output.** A short result overview, then the cost.

Any failure stops the run with a `Result: failure` block; nothing is posted.

## Agents used

| Agent | Step | Role |
|-------|------|------|
| [`senior-engineer-reviewer`](../../agents/senior-engineer-reviewer.md) | 5 | Functional correctness and performance — area `bug`. |
| [`code-simplifier`](../../agents/code-simplifier.md) | 5 | Unnecessary complexity — area `simplification`. |
| [`security-engineer`](../../agents/security-engineer.md) | 5 | Security — area `security`. |
| [`test-coverage-reviewer`](../../agents/test-coverage-reviewer.md) | 5 | Meaningful test coverage — area `test-coverage`. |
| [`conformance-reviewer`](../../agents/conformance-reviewer.md) | 5 | Project rules, framework features, helpers, patterns — area `conformance`. |
| [`quality-assurer`](../../agents/quality-assurer.md) | 5, only with an issue | Checks the change against the issue's acceptance criteria — area `issue-fulfilment`. |

## Human interception points

- **One gate** — the numbered findings list, with `AskUserQuestion`, before anything is posted. No answer stops the run with nothing posted.
- A stop ends the run with a message; settle it and re-run `/paf:review`.

## Orchestration

```text
/paf:review <mr> [issue]
     |
     v
  [skill] mark cost; args, claude CLI, clean tree --fail--> stop, nothing changed
     |
     v
  [skill] paf-vcs view-change-request  -> target, closing issues -> issue or none
     |
     v
  [skill] paf-vcs checkout-change-request  -> review/<mr>, review base
     |
     v
  [skill] paf-review-input.py write --change-request  -> review input file
     |
     v
  [agent] 5 reviewers (+ quality-assurer with an issue), in parallel
     |
     v
  [human] numbered findings: post all / drop <numbers> / post none
     |                                   |
     v  something kept                   v  nothing kept
  [skill] paf-vcs post-review          [skill] paf-vcs comment-change-request
     |      (one review, requests changes)  |      (success comment)
     v                                      v
  [skill] result overview, then cost
```

Legend: `[skill]` = work the skill does itself in the main thread; `[agent]` = a subagent; `[human]` = you. The diagram reads top to bottom.

## Cost reporting

The run reports its cost like any skill that invokes agents, priced from its start mark onward, and prints it last — on a stop too. It is not added to any feature ledger: a review is not a feature of this repository's pipeline, so `/paf:check-out` would never total it. How it is priced: [`paf-report-cost.py`](../../skills/paf-shared/paf-report-cost.py); design rationale: [`architecture.md` §5](../architecture.md#reviewing-an-existing-mrpr-review).

## Related files

- [`skills/paf-review/SKILL.md`](../../skills/paf-review/SKILL.md): the skill.
- [`skills/paf-shared/paf-vcs`](../../skills/paf-shared/paf-vcs): the `view-change-request`, `checkout-change-request`, `list-review-threads`, `post-review` and `comment-change-request` verbs.
- [`skills/paf-shared/paf-review-input.py`](../../skills/paf-shared/paf-review-input.py): the reviewers' input file, with `--change-request` for the review threads.
- [`scripts/install.sh`](../../scripts/install.sh): lists it under Helper skills.
