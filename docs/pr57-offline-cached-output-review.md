# PR #57 offline cached-output review — 2026-12-27

**REAL cached provider output.** Source: [GitHub Actions run #31](https://github.com/Zoro-01x/BusinessNewsApp/actions/runs/52083498591). Seventeen actual Cloudflare `@cf/zai-org/glm-4.7-flash` responses and three pre-model exclusions. No model calls, manual rewrites or extractive substitutions were used for this review.

## Results

- **Summary structure:** 17/17 pass 40–65 words and four complete sentences. Raw word counts range from 40 to 62. Twelve of the 17 had previously failed only because they were under the old 55-word minimum.
- **Hook validation:** 8/17 accepted; 7 rejected; 2 unverified because the old artifact did not cache full article text. No personal-cue requirement is used. EPFO, mortgage and Trump hooks pass.
- **Factual review against stored production-summary excerpts:** 5 pass, 3 confirmed failures, 9 unverified because the old artifact did not cache full article text. Unverified is not treated as proof of correctness or an error.
- **Acceptance is not passed:** 14/17 factual summary acceptance and 10/17 hook acceptance are not met. No claim of zero factual errors across the accepted set.

## Twenty-story table

The raw summaries and full provider responses remain in the linked artifact. This table reports each actual raw hook, exact hook validation reason, raw summary word count, and source-evidence status.

| ID | Story | Words | Raw hook | Hook result / exact reason | Summary factual review |
|---:|---|---:|---|---|---|
| 24195 | Housing sales fall 8% to 103,000 units across 9 cities | 45 | Housing sales drop 8% to 103,000 units in Oct-Dec across nine cities | REJECTED — headline_copy | UNVERIFIED — source excerpt omits 112,096 and 102,818 |
| 24189 | Adjustable-rate mortgages return; payments could jump | 59 | Homeowners face a $1,066 monthly payment hike in 2027 as adjustable-rate mortgages reset | ACCEPTED | UNVERIFIED — source excerpt omits 400,000, 74,000, 2020, 36%, 2008 |
| 24149 | Glean plans hiring one month at a time | 50 | Why Glean CEO Arvind Jain ditched annual hiring plans | ACCEPTED | UNVERIFIED — source excerpt omits 1,500 |
| 24150 | America's aging population | 49 | — | REJECTED — empty_hook | PASS against stored source summary |
| 24152 | Couple moves to Portugal | — | — | EXCLUDED — lifestyle | NOT SENT TO MODEL |
| 24174 | MacKenzie Scott gives $1 billion to food banks | 41 | Waitress fears of eviction now fund $1 billion in food bank aid | ACCEPTED | UNVERIFIED — source excerpt omits $1,000 |
| 24107 | Personal loan comparison article | — | — | EXCLUDED — advertorial | NOT SENT TO MODEL |
| 24083 | AI attack and UBS hypothetical market surprises | 57 | Syz Bank predicts an AI attack could crash a central bank's payments system | ACCEPTED | UNVERIFIED — source excerpt does not contain the full scenario causal detail |
| 23970 | Trump's offshoring review and India's GCC sector | 62 | Trump orders review of US firms shifting jobs overseas, targeting India's booming GCC sector | ACCEPTED | UNVERIFIED — source excerpt omits 3,000 and $100 billion |
| 23975 | West Bengal farmer aid | 45 | West Bengal's ₹1,610 crore farm aid splits payments by land size | ACCEPTED | PASS against stored source summary |
| 23966 | EPFO job record anomalies | 57 | Why did your job history change on the EPFO portal? | ACCEPTED | UNVERIFIED — source excerpt omits 2018 and 2004 |
| 23932 | Millennials and Gen X housing comparison | 44 | Millennials now own more homes than Gen X, a gap of 707,208 units | REJECTED — comparison_scope_mismatch:additions_not_totals | CONFIRMED FAIL — source compares additions, not total homeowners |
| 23919 | Bank credit growth and deposits | 47 | Banks borrow record ₹88,229 crore as credit growth slips below 20% | UNVERIFIED — unsupported_comparison:record_not_in_source | CONFIRMED FAIL — summary says deposits contracted by ₹2 crore; stored source summary says ₹2.86 trillion |
| 23905 | RBI gold-loan NBFC relief | 59 | NBFCs ask RBI for easier rules as gold prices fall | REJECTED — jargon:NBFCs | UNVERIFIED — source excerpt omits 61% and ₹23 trillion |
| 23888 | Nominal GDP growth and tax collections | 49 | Higher nominal GDP growth could boost tax collections for the Centre and states | REJECTED — jargon:GDP | PASS against stored source summary |
| 23891 | Gold price fall and NBFC risk | 43 | Gold price plunge forces NBFCs to tighten lending rules | REJECTED — jargon:NBFCs | UNVERIFIED — source excerpt omits April 1, 2026 and related figure |
| 23894 | Banks return to bond market | 50 | Banks raise record funds as liquidity squeeze forces them to pay more | UNVERIFIED — unsupported_comparison:record_not_in_source | PASS against stored source summary |
| 23871 | NFL referees' salaries and jobs | — | — | EXCLUDED — sports | NOT SENT TO MODEL |
| 23873 | BNPL grocery purchases | 46 | Grocery shoppers using buy now, pay later are driving higher prices | REJECTED — causal_claim_exceeds_source_modality | CONFIRMED FAIL — source says prices could rise; model states that they are being driven up |
| 23836 | Farmer's bull sells for ₹15.51 lakh | 40 | Bullock cart races turned a ₹15,000 bull into a ₹15.51 lakh asset | ACCEPTED | PASS against stored source summary |

## Evidence limitations

The original run artifact stores raw model responses and manual editorial summaries, but not the full fetched source articles. Therefore numeric claims not present in the shorter stored summaries are marked UNVERIFIED rather than rejected. The live test runner now stores full fetched source text in future artifacts so the next offline review can make complete source-level checks without calling a model.

The new offline runner is `scripts/reel_quality_offline_check.py`. It reads a downloaded JSON artifact only and makes no provider or network requests.
