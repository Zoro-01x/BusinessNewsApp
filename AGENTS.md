# Project execution contract

For every non-trivial task, apply this contract before proposing or changing anything.

## First-principles gate
State, in at most 10 lines:
- PROBLEM: one sentence.
- BELIEFS: one per line, each evidence-backed or explicitly marked as an assumption.
- CROSSED OUT: unchecked beliefs and why they are not established.
If evidence is insufficient, state INSUFFICIENT FACTS and identify what was checked. The gate is not a deliverable and must not delay execution.

## Execution
1. Attempt the operation before claiming a blocker. A blocker claim must name the exact tool/API called, exact error, exact file or step attempted, and an alternative attempted. No attempt means no blocker claim.
2. Never attribute failure to permissions or access without fresh evidence contradicting the user's verified settings or screenshot. Treat the user's verification as fact unless new evidence disproves it.
3. Progress means an artifact only: commit SHA, PR number, CI run ID, deployment ID, or live URL check result. Inventory, plans, gates, and mechanics are not progress; keep them to at most three lines.
4. Work in batches until the task is complete or an exact error stops the batch. Do not stop at an intermediate step that can be continued in the same turn.
5. If a path fails, automatically try the next path in this order: local git, GitHub API, connector, file-by-file commit. Report a path switch in one line and continue.
6. Do not repeat apologies, self-analysis, or permission explanations. State the error, fix, and evidence.
7. Final claims require live evidence. A merged PR is not proof of deployment; a deployment is not proof of verification; a passing test is not proof of production behavior.

## Change and release controls
- Show diffs for project-rule changes.
- Never merge a project-rule change without Sam's explicit approval for that rule change, separate from approval to merge code.
- Never merge or deploy code without Sam's explicit approval.
- Preserve all existing branch and production state outside the explicitly approved scope.
