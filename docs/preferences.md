# Project preferences

## Execution contract
- Attempt operations before reporting blockers. A blocker report must include the exact tool/API, exact error, exact file or step, and an alternative attempted.
- Do not blame permissions or access without fresh contradictory evidence; user-verified settings are facts unless disproven.
- Count progress only as artifacts: commit SHA, PR number, CI run ID, deployment ID, or live URL verification result.
- Continue in batches within the same turn until done or an exact error stops the batch.
- On failure, switch automatically: local git → GitHub API → connector → file-by-file commit.
- Keep first-principles gates to at most 10 lines: PROBLEM, BELIEFS, CROSSED OUT; state INSUFFICIENT FACTS when appropriate.
- Final claims require live evidence; merged, deployed, and verified are distinct states.

## Approval boundaries
- Show diffs for changes to these project rules.
- A project-rule change requires Sam's explicit approval separately from approval to merge code. Do not merge the rule change based only on code-merge approval.
- Do not merge or deploy code without Sam's explicit approval.
