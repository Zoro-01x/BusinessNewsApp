# PR #57 quality acceptance and PR #54 reconciliation

## Acceptance criteria

1. A pattern hook must add a personal stake, conflict, contrast or unresolved decision. A shortened/restated headline is not a hook. The prompt contains positive and banned examples; deterministic validation rejects generic "here's why" phrasing and obvious title rewrites. Plain-update stories use the original headline rather than pretending to have a hook.
2. Summaries must pay off the hook by the third sentence and end with a concrete consequence or supported next step. Defensive meta-caveat endings are rejected unless the source is explicitly speculative or advertorial; even then, uncertainty belongs earlier, not as a substitute for payoff.
3. Relevant News has two independent link types: \`causal\` requires explicit cause/effect language; \`topic\` requires shared named-entity evidence or same sector/topic evidence and uses publication chronology only. Topic links are explicitly labelled "Topic link" and their reason states that they do not claim causation. Candidate search remains bounded to 30 days. The acceptance target is at least three links per detail page where the database has sufficient eligible candidates; the 20-story coverage report must show the measured percentage and evidence terms.
4. Advertorial/personal-finance advice, lifestyle and sports records are retained in storage but bypass pattern generation and are pushed below business/markets stories in the default reader feed. The 20-story evidence report lists each excluded/downranked record and reason.
5. The live LLM comparison must call the app's real \`SummaryRunBudget\` and parser on fetched source article text using only the OpenRouter \`:free\` model. It writes actual model output next to the existing manual editorial baseline. No manual rewrite may be substituted for a missing provider response. Missing credentials, inaccessible article text, provider errors and rate limits are explicit failed rows.
6. Preview screenshots must be captured by Playwright against the actual Vercel branch deployment: feed, detail page, and the Relevant News component. Screenshots and the 20-story database coverage report are uploaded as CI artifacts. No mock UI or generated screenshots.
7. No production DB migration, ingestion dispatch, production deployment promotion, or merge is part of this work.

## PR #54 overlap reconciliation — do not merge either PR yet

PR #54 changes \`backend/database.py\`, \`backend/ingestion.py\`, \`backend/llm_summarization.py\`, \`backend/routers/stories.py\`, summarizer tests, \`frontend/app.js\`, and \`frontend/index.html\`. PR #57 changes several of the same files. In particular, both PRs alter the summarization prompt and structured response contract.

Required reconciliation sequence after quality review:
- Keep PR #54 open and unmerged.
- Compare its latest head against the updated PR #57 head; do not cherry-pick or merge it blindly.
- Resolve to one JSON contract and one provider call. Preserve PR #57's \`pattern\`, \`hook_headline\`, \`what\`, \`why\`, \`gains\`, \`loses\`, \`what_next\`, and \`source_sides_present\`; incorporate PR #54's \`glossary\` and \`why_it_matters\` only after agreeing field-level validation and fallback behavior.
- Merge the two prompt requirements into one prompt: hook/payoff/caveat constraints plus glossary constraints. No competing prompt replacement and no second model call.
- Reconcile DB migrations additively and idempotently; preserve existing records and both sets of nullable fields.
- Reconcile ingestion so excluded content skips pattern generation, while eligible content persists both pattern and glossary metadata.
- Reconcile the reader UI so pattern hooks and detail view do not drop glossary/why-it-matters content.
- Add regression tests for the combined schema, 55–65-word summary, hook quality, caveat ending, source-backed gains/losses, legacy rows and reader rendering.
- Rebase/update PR #54 only after the combined contract is agreed; rerun CI and preview evidence on both branches. Close neither PR automatically.

## Evidence status

The existing 20-row document is a manual editorial baseline. It is not live model evidence. The new controlled test and preview artifact workflows are intended to produce separate, labelled evidence. If the required credentials or preview access are unavailable, the report must say so and approval remains blocked.
