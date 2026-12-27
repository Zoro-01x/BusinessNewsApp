# PR #57 quality acceptance and PR #54 reconciliation

## Acceptance criteria

1. A pattern hook must add a personal stake, concrete conflict/consequence or unresolved decision. A shortened/restated headline is not a hook. The hook's concrete subject must be supported by its own summary; a hook copied from another story is rejected. The prompt contains no story-specific hook examples to copy. Plain-update stories retain the original headline rather than pretending to have a hook.
2. Summaries must contain exactly four complete sentences and 55–65 words (target 60). Sentence three must pay off the hook with the strongest supported fact; sentence four must end with a concrete consequence or supported next step. Defensive meta-caveat endings are rejected.
3. Relevant News has two independent link types: \`causal\` requires explicit cause/effect language; \`topic\` requires shared named-entity evidence or same sector/topic evidence and uses publication chronology only. Topic links are explicitly labelled "Topic link" and their reason states that they do not claim causation. Candidate search remains bounded to 30 days. The acceptance target is at least three links per detail page where the database has sufficient eligible candidates; the 20-story coverage report must show the measured percentage and evidence terms.
4. Advertorial/personal-finance advice, lifestyle and sports records are retained in storage but bypass pattern generation and are pushed below business/markets stories in the default reader feed. The 20-story evidence report lists each excluded/downranked record and reason.
5. The live LLM comparison must call the app's real \`SummaryRunBudget\` and parser on fetched source article text using only the OpenRouter \`:free\` model. It writes actual model output next to the existing manual editorial baseline. No manual rewrite may be substituted for a missing provider response. Missing credentials, inaccessible article text, provider errors and rate limits are explicit failed rows.
6. Preview screenshots must be captured by Playwright against the actual Vercel branch deployment: feed, detail page, and the Relevant News component. Screenshots and the 20-story database coverage report are uploaded as CI artifacts. No mock UI or generated screenshots.
7. No production DB migration, ingestion dispatch, production deployment promotion, or merge is part of this work.

## PR #54 overlap reconciliation — do not merge either PR yet

Verified against GitHub on 2026-12-27:
- PR #54 head: `f38b615079b7af7b53d54017ca12407b72cf915e`; state OPEN, unmerged.
- PR #57 head at this reconciliation point: `7a87fee9bf53b0079e6fd05232319dfa287c6b36`; state OPEN, unmerged.
- Both target `master` at `7f77cebea0e9995fd5d54dd67ffc752472457ee3`.
- Exact shared paths: `backend/database.py`, `backend/ingestion.py`, `backend/llm_summarization.py`, `backend/routers/stories.py`, `backend/tests/test_llm_summarization.py`, `frontend/app.js`, `frontend/index.html`, and `frontend/tests/unit.test.mjs`.
- PR #54-only paths: `frontend/lib/story-context.mjs`, `frontend/styles.css`, and `tests/test_ingestion_fix.py`.

Both PRs change the summarization prompt and response contract. The main conflict is semantic, not just textual: the merged response must preserve pattern/hook/payoff fields and glossary/why-it-matters fields under one validation and fallback contract.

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

The existing 20-row document is a manual editorial baseline. It is not live model evidence.

### Verified run results — 2026-12-27

- CI run [#243](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52084354927): PASS — backend tests, root tests, frontend tests, dispatcher tests, and SQLite five-source fixture.
- Latest successful REAL LLM-output run [#31](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52083498591): 17 eligible stories produced actual Cloudflare `@cf/zai-org/glm-4.7-flash` responses; 5/17 summaries passed the app validator, 12/17 failed, and only 1 hook was accepted by the app. Three stories were excluded before pattern generation. The artifact contains the 20-row raw-output table. This is not a passing quality result.
- Latest LLM attempt [#34](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52084198863): 0/17 model responses. Cloudflare, Groq and OpenRouter all returned HTTP 429; the artifact's extractive fallback is not model output and is not counted as such.
- Preview evidence [#34](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52084198861): blocked by Vercel SSO. All 20 detail API requests returned HTTP 200 with `text/html`, not JSON. No feed/detail/relevant screenshots were captured and no relevance coverage percentage can be reported.
- The three junk/ad/lifestyle/sports records were excluded before pattern generation. They remain stored and are downranked in the default feed; they are not deleted or fully hidden.

Quality approval remains blocked by low summary acceptance, limited accepted hooks, provider rate limits, and unavailable preview access. Neither PR is merged.
