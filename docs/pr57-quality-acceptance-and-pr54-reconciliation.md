# PR #57 quality acceptance and PR #54 reconciliation

## Acceptance criteria

1. A pattern hook must add a personal stake, concrete conflict/consequence or unresolved decision. A shortened/restated headline is not a hook. The hook's concrete subject must be supported by its own summary; a hook copied from another story is rejected. The prompt contains no story-specific hook examples to copy. Plain-update stories retain the original headline rather than pretending to have a hook.
2. Summaries must contain exactly four complete sentences and 40–65 words (target 60). A useful 40–54-word summary is accepted; the word count is reported. Sentence three should pay off the hook with the strongest supported fact; sentence four should end with a supported consequence or next step. Defensive meta-caveat endings are rejected.
3. Relevant News has two independent link types: \`causal\` requires explicit cause/effect language; \`topic\` requires shared named-entity evidence or same sector/topic evidence and uses publication chronology only. Topic links are explicitly labelled "Topic link" and their reason states that they do not claim causation. Candidate search remains bounded to 30 days. The acceptance target is at least three links per detail page where the database has sufficient eligible candidates; the 20-story coverage report must show the measured percentage and evidence terms.
4. Advertorial/personal-finance advice, lifestyle and sports records are retained in storage but bypass pattern generation and are pushed below business/markets stories in the default reader feed. The 20-story evidence report lists each excluded/downranked record and reason.
5. The live LLM comparison must call the app's real \`SummaryRunBudget\` and parser on fetched source article text using only the OpenRouter \`:free\` model. It writes actual model output next to the existing manual editorial baseline. No manual rewrite may be substituted for a missing provider response. Missing credentials, inaccessible article text, provider errors and rate limits are explicit failed rows.
6. Preview screenshots are reviewed by Sam opening the actual Vercel branch deployment; do not spend provider or CI budget on SSO bypasses. Exact preview URL: https://business-news-app-git-feat-reel-psychology-story-chain-aariv2.vercel.app. Click a story card, open its detail page, scroll to Relevant News, inspect Upstream/Downstream links and their Topic/Causal labels, then capture feed, detail and Relevant News screenshots if needed. No mock UI or generated screenshots.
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

The original 20-row document is a manual editorial baseline built from 20 actual production feed records retrieved on 2026-12-26. The raw LLM output is a separate REAL artifact.

### Cached REAL output — offline review

The full 20-story word-count, raw-hook, exact rejection-reason and factual-evidence table is in [docs/pr57-offline-cached-output-review.md](pr57-offline-cached-output-review.md).

- Source artifact: [run #31](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52083498591), 17 actual Cloudflare `@cf/zai-org/glm-4.7-flash` responses plus 3 pre-model exclusions.
- Word-count root cause: 12/17 were rejected solely for being under the old 55-word floor. All 17 raw summaries were 40–62 words and four sentences. Under the new 40–65 structural validator, **17/17 pass structure** without another provider call.
- Hook gate: **8/17 accepted** by the new source-aware validator; 7 rejected with exact reasons (headline copy, empty hook, comparison scope, jargon, or causal overstatement); 2 remain unverified against the full source because the old artifact did not cache article text. EPFO, mortgage and Trump hooks pass without personal-cue rules.
- Factual review against the stored production summary excerpts: 5/17 fully supported; 3 confirmed failures (millennial additions misrepresented as total homeownership; deposits ₹2 crore versus source ₹2.86 trillion; BNPL possibility upgraded to asserted causation); 9 need full article text. The artifact lacks source article text, so these 9 are not treated as either correct or incorrect. This means factual acceptance is not yet 14/17 and the zero-error gate is not passed.
- Offline runner: `scripts/reel_quality_offline_check.py` reads the downloaded JSON artifact only; it makes no network/provider requests. The live test runner now stores fetched source text for future offline checks.

### Relevant News coverage

- Production-derived snapshot: `backend/tests/fixtures/reel_production_20_story_direction_snapshot.json`, sourced from the documented 20-story production evidence table.
- The documented snapshot has one two-way gold-loan topic pair: two stories with one direction link each; the other 18 have no directional links meeting threshold.
- Stories with at least 3 direction links: **0/20 = 0%**.
- This is a production-derived editorial evidence snapshot, not a raw DB export or a fresh production DB query. It is not represented as a full current database measurement.

### CI, provider and preview

- CI run [#295](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52097820204): PASS — backend, root, frontend, dispatcher and SQLite fixture tests.
- An automatic push trigger accidentally launched live run [#49](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52097229442) before the expensive workflow was changed to manual-only. It returned **0/17 raw responses**; Cloudflare, Groq and OpenRouter all returned HTTP 429. This was not the planned final live run and is not counted as quality evidence.
- Preview workflow [#48](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52097229443) failed at Vercel SSO. No bypass was attempted. The branch deployment is READY and the exact alias above is verified; Sam can open it directly and inspect screenshots.
- Both expensive PR57 workflows are now `workflow_dispatch` only. Further code pushes will not trigger another 20-story provider test or preview browser run.
- Three junk/ad/lifestyle/sports records remain excluded before pattern generation and are downranked, not deleted or fully hidden.

**Acceptance status:** NOT PASSED. Structural summary acceptance is 17/17, but hook acceptance is 8/17 and factual review is incomplete (5 supported, 3 confirmed errors, 9 unverified). Relevant News three-link coverage is 0/20. PR #57 remains open and unmerged.
