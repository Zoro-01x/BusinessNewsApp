# BusinessNewsApp Ingestion — ADK Specs

Status: approved by Sam on 2026-12-15 (simplified plan).
Decisions recorded: **Turso** database, **every 15 minutes**, **Python ADK**.
No code is written by this document. Build order is one worker at a time, each tested before the next.

## Goal in one line

The existing RSS news pipeline becomes 4 automatic workers in a line, running in Google Cloud every 15 minutes. The website on Vercel does not change.

## Flow

RSS feeds -> Fetch -> Sort -> Check -> Finish -> Database (Turso) -> Website

- News stays auto-only from trusted RSS. No manual adding, no approval queue.
- Nothing is invented: no fake stories, dates, or categories.
- Your personal Notes feature is not part of this system. It stays in the browser (`localStorage`) exactly as built. Worker 4 only writes the 60-word card summary and related-story links.

## Worker 1 — Fetch

- Job: get new stories from the enabled RSS sources, remove repeats, extract title/body/image.
- Tools: fetch feed (with retry per feed), list enabled sources, dedupe lookup by GUID/link, extract article content/image.
- In: scheduled run. Out: clean new story records only.
- Check: running the same feeds twice adds zero duplicates; one dead feed never kills the run; every feed is attempted and logged.

## Worker 2 — Sort (classify)

- Job: put each story in the right category/subcategory/tags using the existing taxonomy keyword map.
- Tools: taxonomy classifier (headline evidence weighs most).
- In: fetched story. Out: classified story with the keywords used as evidence.
- Check: matches the existing taxonomy test expectations; unknown stories are marked uncategorized, never guessed.

## Worker 3 — Check (quality)

- Job: reject bad stories before saving — wrong date format, untrusted source, duplicate risk, or not business-relevant.
- Tools: record validator (date, source trust, duplicate risk, relevance).
- In: classified story. Out: pass, or reject with a reason code (logged and dropped; no human queue).
- Check: duplicate/bad-date/off-topic test stories are rejected; good stories pass unchanged.

## Worker 4 — Finish (summary + related)

- Job: write the 60-word summary card, and find related stories.
- Tools: summarizer (existing, word-count validated), related scorer (deterministic rules: same entity +50, same keyword +30, cause/effect +25, same thread +20, same category +10, same country +5, recent +10/+3; show only score 40 or more, max 5).
- In: checked story. Out: story with `summary_60` and `related_links`.
- Check: every summary passes the 60-word validation; related links obey the score threshold and never include the story itself.

## Storage and schedule

- One database: **Turso** — the single source of truth (seeded once from the current SQLite DB at migration time, a later build step).
- **Cloud Scheduler every 15 minutes** starts one ingestion run on Vertex AI Agent Engine.
- Vercel stays read-only: it serves the website/API from Turso. The current `/tmp` DB-copy logic and the web-process poller are removed only at the migration build step, not by this spec.
- Local development after migration: read from Turso (dev database) or a disposable local mirror. The production DB is never committed to git again.

## Deployment checklist (build steps, in order)

1. GCP project + billing alerts (warning/spend thresholds set by Sam; nothing spent by this spec).
2. One least-privilege service account: Agent Engine use on this agent only, read only the named secrets, write logs/metrics. No Owner/Editor.
3. Secret Manager holds the Turso URL/token and any summarizer key — names only in specs, values entered by Sam, never in code.
4. Deploy the 4 workers to Vertex AI Agent Engine (Python ADK).
5. Cloud Scheduler every 15 minutes triggers a run.
6. Cloud Logging: one structured log per run and per story (agent, latency, tokens, estimated cost, status, retries).
7. Cloud Monitoring: dashboard + alerts for runs/day, stories/day, per-feed errors, latency, and cost per story.
8. Shadow test: run the new pipeline beside the current one and compare output before any cutover. Website cutover is a separate approval.

## Build order (one worker at a time)

1. Worker 1 Fetch + its duplicate/retry checks.
2. Worker 2 Sort + taxonomy regression checks.
3. Worker 3 Check + rejection checks.
4. Worker 4 Finish + summary/related checks.
5. Orchestration (Fetch -> Sort -> Check -> Finish -> Store), then Turso migration, then deployment checklist above.

## Non-goals

- No Azure or AWS. No generic chatbot. No website/UI changes. No manual news adding.
- This spec alone does not unfreeze the live site — the freeze ends only when the Turso + Scheduler migration steps are built and approved.
