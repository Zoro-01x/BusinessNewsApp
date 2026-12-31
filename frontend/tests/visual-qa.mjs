import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { resolve, extname, sep } from "node:path";
import { chromium } from "playwright";
import { mkdir, writeFile } from "node:fs/promises";
import { cleanSummaryText } from "../lib/summary-clean.mjs";

const root = resolve("frontend");
const apiBase = process.env.WORDDS_API_BASE || "https://business-news-app.vercel.app";
const port = Number(process.env.VISUAL_QA_PORT || 4173);
const baseUrl = process.env.BASE_URL || "http://127.0.0.1:" + port;
const failures = [];
const results = { apiBase, baseUrl, viewports: [], screenshots: [], detailMeasurements: [], relatedSectionScreenshots: [], serviceWorkers: [], consoleErrors: [], httpErrors: [], failedApiResponses: [], brokenImages: [], failedRequests: [], imageHttpFailures: [], navDiagnostics: [], projectsNavClicks: [], sheetLayerAudit: [] };

const mime = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json", ".json": "application/json"
};

const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url || "/", "http://127.0.0.1:" + port);
    if (/^\/(stories(?:\/[^/]*){0,2}|categories|sources)$/.test(url.pathname)) {
      const upstream = await fetch(new URL(req.url, apiBase), { headers: { Accept: "application/json" } });
      const headers = { "Content-Type": upstream.headers.get("content-type") || "application/json", "Cache-Control": "no-store" };
      const snapshot = upstream.headers.get("x-feed-snapshot-max-id");
      if (snapshot) headers["X-Feed-Snapshot-Max-Id"] = snapshot;
      res.writeHead(upstream.status, headers);
      res.end(Buffer.from(await upstream.arrayBuffer()));
      return;
    }
    let relative = url.pathname === "/app" || url.pathname === "/" ? "index.html" : url.pathname === "/sw.js" ? "sw.js" : url.pathname.startsWith("/assets/") ? url.pathname.slice("/assets/".length) : url.pathname.slice(1);
    const file = resolve(root, relative);
    if (file !== root && !file.startsWith(root + sep)) { res.writeHead(403); res.end("forbidden"); return; }
    const info = await stat(file);
    if (!info.isFile()) { res.writeHead(404); res.end("not found"); return; }
    const headers = { "Content-Type": mime[extname(file)] || "application/octet-stream" };
    if (url.pathname === "/sw.js") headers["Service-Worker-Allowed"] = "/";
    res.writeHead(200, headers);
    res.end(await readFile(file));
  } catch (error) {
    res.writeHead(502, { "Content-Type": "text/plain" });
    res.end(String(error));
  }
});

await mkdir("artifacts/wordds-visual-qa", { recursive: true });
if (!process.env.BASE_URL) await new Promise((resolveListen) => server.listen(port, "127.0.0.1", resolveListen));

let browser;
try {
  // Confirm the production API is reachable before launching browser cases.
  const probe = await fetch(apiBase + "/stories?limit=2&offset=0", { headers: { Accept: "application/json" } });
  if (!probe.ok) throw new Error("Production stories API returned HTTP " + probe.status);
  const probeRows = await probe.json();
  if (!Array.isArray(probeRows) || probeRows.length === 0) throw new Error("Production stories API returned no stories");
  const liveResponse = await fetch(apiBase + "/stories?limit=100&offset=0", { headers: { Accept: "application/json" } });
  if (!liveResponse.ok) throw new Error("Production 99-story audit returned HTTP " + liveResponse.status);
  const liveRows = (await liveResponse.json()).slice(0, 99);
  const coverageSample = liveRows.slice(0, 20);
  const coverageRows = await Promise.all(coverageSample.map(async (story) => {
    try {
      const response = await fetch(apiBase + "/stories/" + encodeURIComponent(story.id) + "/connections", { headers: { Accept: "application/json" } });
      const rows = response.ok ? await response.json() : null;
      return { id: story.id, headline: story.headline, status: response.status, count: Array.isArray(rows) ? rows.length : null };
    } catch (error) {
      return { id: story.id, headline: story.headline, status: 0, count: null, error: String(error) };
    }
  }));
  results.matchmakerCoverage20 = {
    sampled: coverageRows.length,
    withOneOrMore: coverageRows.filter(row => row.count >= 1).length,
    withThreeOrMore: coverageRows.filter(row => row.count >= 3).length,
    zero: coverageRows.filter(row => row.count === 0).length,
    failures: coverageRows.filter(row => row.count === null).length,
    stories: coverageRows
  };
  const newestInsertedStoryId = 26373;
  const newestStoryResponse = await fetch(apiBase + "/stories/" + newestInsertedStoryId, { headers: { Accept: "application/json" } });
  const newestConnectionsResponse = await fetch(apiBase + "/stories/" + newestInsertedStoryId + "/connections", { headers: { Accept: "application/json" } });
  const newestStory = newestStoryResponse.ok ? await newestStoryResponse.json() : null;
  const newestConnections = newestConnectionsResponse.ok ? await newestConnectionsResponse.json() : null;
  results.newestInsertedStory = {
    id: newestInsertedStoryId,
    storyStatus: newestStoryResponse.status,
    headline: newestStory?.headline || null,
    summary: newestStory?.summary_60 || null,
    connectionsStatus: newestConnectionsResponse.status,
    connectionsCount: Array.isArray(newestConnections) ? newestConnections.length : null
  };
  if (results.matchmakerCoverage20.failures) failures.push("Matchmaker coverage API failed for " + results.matchmakerCoverage20.failures + " of 20 stories");
  const contaminatedBefore = liveRows.filter(row => String(row.summary_60 || "") !== cleanSummaryText(row.summary_60, row.author));
  const contaminatedAfter = liveRows.filter(row => {
    const cleaned = cleanSummaryText(row.summary_60, row.author);
    return /^(?:illustration|photo(?:graph)?|image|graphic)\\s*:|^Subrata\\s+Panda\\b/i.test(cleaned);
  });
  results.summaryCleaningAudit = {
    requested: 99, received: liveRows.length,
    affectedBefore: contaminatedBefore.length, affectedAfter: contaminatedAfter.length,
    affectedStoryIds: contaminatedBefore.map(row => row.id)
  };
  if (liveRows.length < 90 || liveRows.length > 99) failures.push("Expected 90–99 in-scope live API stories for summary-cleaning audit; received " + liveRows.length);
  if (contaminatedAfter.length) failures.push("Summary cleaner left " + contaminatedAfter.length + " known credit/byline prefixes");
  if (process.env.EXPECT_BASE_URL && baseUrl !== process.env.EXPECT_BASE_URL) failures.push("Production baseUrl mismatch: " + baseUrl);
  results.productionProbe = { status: probe.status, stories: probeRows.length, firstStoryId: probeRows[0].id };

  browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
  // Verify the requested production story and capture its actual mobile detail UI.
  {
    const initialFeedForSavedTest = await (await fetch(apiBase + "/stories?limit=100&offset=0")).json();
    const chronologicalForSavedTest = await (await fetch(apiBase + "/stories?limit=100&offset=0&sort=recent")).json();
    const initialIdsForSavedTest = new Set(initialFeedForSavedTest.map(story => String(story.id)));
    const oldSavedCandidate = chronologicalForSavedTest.slice().reverse().find(story => !initialIdsForSavedTest.has(String(story.id)));
    if (!oldSavedCandidate) throw new Error("Could not find an aged-out story ID outside the initial 100-story feed pool");
    const oldSavedStoryId = String(oldSavedCandidate.id);
    results.oldSavedStoryCandidate = { id: oldSavedStoryId, headline: oldSavedCandidate.headline, notInInitial100: true };
    const qaContext = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true });
    await qaContext.addInitScript(({ api, oldId }) => {
      localStorage.setItem("bn.api", api);
      localStorage.setItem("wordds.store.v1", JSON.stringify({
        version: 1,
        projects: [{ id: "qa-old-story-project", title: "QA old saved story" }],
        projectStories: [{ projectId: "qa-old-story-project", storyId: oldId, added: "2026-01-01T00:00:00.000Z" }],
        notes: [],
        migrationVersion: 1
      }));
      localStorage.setItem("wordds.feedprefs.v1", JSON.stringify({version:1,onboardingDismissed:true,theme:"light",feedView:"compact",activePrefId:null,prefs:[]}));
    }, { api: apiBase, oldId: oldSavedStoryId });
    const qaPage = await qaContext.newPage();
    const firstPageDiagnostics = { console: [], pageErrors: [], failedRequests: [], responses: [] };
    qaPage.on("console", msg => { if (msg.type() === "error") firstPageDiagnostics.console.push(msg.text()); });
    qaPage.on("pageerror", error => firstPageDiagnostics.pageErrors.push(error.message));
    qaPage.on("requestfailed", request => firstPageDiagnostics.failedRequests.push({ url: request.url(), error: request.failure()?.errorText || "failed" }));
    qaPage.on("response", response => { if (response.status() >= 400) firstPageDiagnostics.responses.push({ url: response.url(), status: response.status() }); });
    await qaPage.goto(baseUrl + "/app", { waitUntil: "domcontentloaded", timeout: 60000 });
    try {
      await qaPage.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    } catch (error) {
      results.firstPageDebug = { ...firstPageDiagnostics, url: qaPage.url(), title: await qaPage.title(), bodyText: (await qaPage.locator("body").innerText().catch(() => "")).slice(0, 2500), appHtml: (await qaPage.locator("#app").innerHTML().catch(() => "")).slice(0, 5000), scripts: await qaPage.locator("script").evaluateAll(nodes => nodes.map(x => x.src)), storyRows: await qaPage.locator(".story-row").count() };
      const debugPath = "artifacts/wordds-visual-qa/first-page-debug-mobile.png";
      await qaPage.screenshot({ path: debugPath, fullPage: true });
      results.screenshots.push(debugPath);
      throw error;
    }
    // Category tabs must fetch their own server-filtered corpus, not filter the first 100 rows.
    const categoryData = await (await qaPage.request.get(apiBase + "/categories")).json();
    const populatedCategories = categoryData.filter(category => Number(category.story_count) > 0);
    const categoryAudit = [];
    for (const category of populatedCategories) {
      const response = await qaPage.request.get(apiBase + "/stories?category=" + encodeURIComponent(category.slug) + "&limit=500&offset=0");
      const rows = response.ok() ? await response.json() : [];
      categoryAudit.push({ slug: category.slug, name: category.name, expected: category.story_count, status: response.status(), returned: rows.length });
    }
    results.categoryAudit = categoryAudit;
    const emptyPopulated = categoryAudit.filter(row => row.expected > 0 && row.returned === 0);
    if (emptyPopulated.length) failures.push("Categories with DB stories returned no rows: " + JSON.stringify(emptyPopulated));
    const visibleTabs = qaPage.locator(".category-tabs [data-category]");
    const categoryScreenshots = [];
    for (const category of populatedCategories.slice(0, 2)) {
      const tab = qaPage.locator('.category-tabs [data-category="' + category.slug + '"]');
      await tab.click();
      await qaPage.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
      const count = await qaPage.locator(".story-row").count();
      categoryScreenshots.push({ slug: category.slug, name: category.name, count, screenshot: "artifacts/wordds-visual-qa/category-" + category.slug + "-390x844.png" });
      await qaPage.screenshot({ path: categoryScreenshots.at(-1).screenshot, fullPage: true });
      results.screenshots.push(categoryScreenshots.at(-1).screenshot);
      if (!count) failures.push("Category tab rendered zero rows: " + category.slug);
    }
    results.categoryTabScreenshots = categoryScreenshots;
    const oldStory = await qaPage.request.get(apiBase + "/stories/" + encodeURIComponent(oldSavedStoryId));
    results.oldSavedStoryApi = { status: oldStory.status(), id: oldStory.ok() ? (await oldStory.json()).id : null };
    if (!oldStory.ok()) failures.push("Aged-out saved story " + oldSavedStoryId + " is unavailable for project hydration test");
    await qaPage.locator('.bottom-nav [data-action="projects"]').click();
    await qaPage.locator('.project-row[data-project="qa-old-story-project"]').waitFor({ state: "visible", timeout: 10000 });
    await qaPage.locator('.project-row[data-project="qa-old-story-project"]').click();
    const oldProjectStorySelector = '.project-story[data-story="' + oldSavedStoryId + '"]';
    await qaPage.locator(oldProjectStorySelector).waitFor({ state: "visible", timeout: 30000 });
    results.oldSavedStoryProject = { rendered: true, id: oldSavedStoryId, title: await qaPage.locator(oldProjectStorySelector + " h3").innerText() };
    await qaPage.locator('.back-button[data-action="back"]').click();
    await qaPage.locator('.bottom-nav [data-action="feed"]').click();
    await qaPage.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    // Batch 1 intentional change: default feed cards are Compact (headline + 1-line teaser).
    const excerptAudit = await qaPage.locator(".story-teaser").first().evaluate(element => ({lineClamp:getComputedStyle(element).webkitLineClamp,whiteSpace:getComputedStyle(element).whiteSpace,display:getComputedStyle(element).display,height:Math.round(element.getBoundingClientRect().height),lineHeight:getComputedStyle(element).lineHeight}));
    results.feedExcerptAudit = excerptAudit;
    if (excerptAudit.lineClamp !== "1" || excerptAudit.whiteSpace === "nowrap" || !["-webkit-box", "flow-root"].includes(excerptAudit.display)) failures.push("Feed compact teaser is not configured for one-line clamping: " + JSON.stringify(excerptAudit));
    if (await qaPage.locator('[data-action="toggle-save"]').count() === 0) failures.push("Feed cards are missing the Save (bookmark) button");
    const feedPath = "artifacts/wordds-visual-qa/feed-p0-390x844.png";
    await qaPage.screenshot({ path: feedPath, fullPage: true });
    results.screenshots.push(feedPath);
    const proof = await qaPage.evaluate(async () => {
      const storyResponse = await fetch("/stories/26246", { headers: { Accept: "application/json" } });
      const connectionResponse = await fetch("/stories/26246/connections", { headers: { Accept: "application/json" } });
      const story = storyResponse.ok ? await storyResponse.json() : null;
      const connections = connectionResponse.ok ? await connectionResponse.json() : null;
      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.dataset.story = "26246";
      trigger.textContent = "Open QA story";
      document.body.appendChild(trigger);
      if (storyResponse.ok) trigger.click();
      return { storyStatus: storyResponse.status, connectionsStatus: connectionResponse.status, headline: story?.headline || null, connections: Array.isArray(connections) ? connections : null, connectionCount: Array.isArray(connections) ? connections.length : null, openedThroughDelegatedUI: true };
    });
    await qaPage.locator(".detail-title").waitFor({ state: "visible", timeout: 30000 }).catch(() => {});
    await qaPage.locator(".section-title").filter({ hasText: "Relevant news" }).waitFor({ state: "visible", timeout: 30000 }).catch(() => {});
    await qaPage.locator('[data-connections-state="loading"]').waitFor({ state: "detached", timeout: 30000 }).catch(() => {});
    const ui = { titleVisible: await qaPage.locator(".detail-title").isVisible().catch(() => false), relatedHeadingVisible: await qaPage.locator(".section-title").filter({ hasText: "Relevant news" }).isVisible().catch(() => false), relatedRows: await qaPage.locator(".relevant-row:not(.continue-row)").count() };
    results.story26246 = { ...proof, ui, screenshot: "artifacts/wordds-visual-qa/story-26246-mobile.png" };
    await qaPage.screenshot({ path: results.story26246.screenshot, fullPage: true });
    results.screenshots.push(results.story26246.screenshot);
    if (proof.storyStatus !== 200 || proof.connectionsStatus !== 200 || !proof.headline) failures.push("Story 26246 production API did not return story and connections successfully: " + JSON.stringify(proof));
    if (proof.connectionCount > 0 && (!ui.relatedHeadingVisible || ui.relatedRows !== proof.connectionCount)) failures.push("Story 26246 connections API and mobile detail UI do not match: " + JSON.stringify({ proof, ui }));
    if (proof.connectionCount === 0) failures.push("Story 26246 has zero persisted Matchmaker connections; mobile related section is therefore absent.");
    await qaContext.close();
  }

  const viewports = [
    { name: "390x844", width: 390, height: 844, mobile: true },
    { name: "360x640", width: 360, height: 640, mobile: true },
    { name: "1200x800", width: 1200, height: 800, mobile: false }
  ];

  // Dedicated detail-only pass measures the longest real feed summary at each viewport.
  for (const viewport of viewports) {
    const dc = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height }, deviceScaleFactor: 1 });
    await dc.addInitScript((api) => { localStorage.setItem("bn.api", api); localStorage.setItem("wordds.feedprefs.v1", JSON.stringify({version:1,onboardingDismissed:true,theme:"light",feedView:"compact",activePrefId:null,prefs:[]})); }, apiBase);
    const dp = await dc.newPage();
    await dp.goto(baseUrl + "/app", { waitUntil: "domcontentloaded", timeout: 60000 });
    await dp.locator(".story-row").first().waitFor({ state: "visible" });
    const target = await dp.locator(".story-row").evaluateAll(rows => rows.map(row => ({ id: row.dataset.story, chars: row.querySelector(".story-teaser,.story-excerpt")?.innerText.length || 0 })).sort((a,b) => b.chars-a.chars)[0]);
    await dp.locator('.story-row[data-story="' + target.id + '"]').click();
    await dp.locator(".detail-summary").waitFor({ state: "visible" });
    if (!(await dp.locator("[data-action=add-to-project]").isVisible())) failures.push("+Project action is not visible at " + viewport.name);
    const detailImage = dp.locator(".detail-image:not([hidden])");
    if (await detailImage.count()) await detailImage.evaluate(img => img.complete ? true : new Promise(resolve => { img.addEventListener("load", () => resolve(true), { once: true }); img.addEventListener("error", () => resolve(false), { once: true }); setTimeout(() => resolve(false), 5000); }));
    const m = await dp.evaluate(() => { const box = sel => { const e=document.querySelector(sel); if(!e)return null; const r=e.getBoundingClientRect(); return {top:Math.round(r.top),bottom:Math.round(r.bottom),width:Math.round(r.width),height:Math.round(r.height),fontSize:getComputedStyle(e).fontSize}; }; const e=document.querySelector(".detail-summary"),r=e.getBoundingClientRect(); return {summaryTop:Math.round(r.top),summaryBottom:Math.round(r.bottom),summaryHeight:Math.round(r.height),summaryLines:Math.round(r.height/parseFloat(getComputedStyle(e).lineHeight)),summaryFontSize:getComputedStyle(e).fontSize,header:box(".back-row"),category:box(".category-label"),topic:box(".detail-title"),image:box(".detail-image"),topicRegion:box(".detail-top"),metadata:box(".detail-meta"),totalContent:box(".detail-actions"),scrollHeight:e.scrollHeight,clientHeight:e.clientHeight,scrollY:scrollY,viewportHeight:innerHeight}; });
    const visible = m.summaryTop >= 0 && m.summaryBottom <= viewport.height && m.scrollHeight <= m.clientHeight && m.scrollY === 0;
    results.detailMeasurements.push({viewport:viewport.name,storyId:target.id,longestSummaryChars:target.chars,...m,summaryVisible:visible});
    if(viewport.mobile && !visible) failures.push("Detail summary not fully visible without scrolling at "+viewport.name);
    const path="artifacts/wordds-visual-qa/detail-"+viewport.name+".png"; await dp.screenshot({path}); results.screenshots.push(path);
    if (viewport.mobile) {
      await dp.locator("[data-action=back]").click();
      await dp.locator(".story-row").first().waitFor({ state: "visible" });
      const candidateIds = await dp.locator(".story-row").evaluateAll(rows => rows.slice(0, 50).map(row => row.dataset.story));
      let captured = false;
      for (const storyId of candidateIds) {
        await dp.locator('.story-row[data-story="' + storyId + '"]').click();
        await dp.locator(".detail-summary").waitFor({ state: "visible" });
        await dp.locator('[data-connections-state="loading"]').waitFor({ state: "detached", timeout: 30000 }).catch(() => {});
        const relatedCount = await dp.locator(".relevant-row:not(.continue-row)").count();
        if (relatedCount > 0) {
          const heading = dp.locator(".section-title").filter({ hasText: "Relevant news" });
          // The detail DOM re-renders when connections settle and on poll
          // refreshes, which can detach the target mid-scroll (master runs
          // 52982663508/52983237241). Locators re-resolve, so retry briefly;
          // the hook-text assertion below still guards real failures.
          const scrollSeen = async (locator) => {
            for (let attempt = 0; attempt < 3; attempt++) {
              try { await locator.scrollIntoViewIfNeeded({ timeout: 5000 }); return true; }
              catch (e) { await dp.waitForTimeout(300); }
            }
            return false;
          };
          await scrollSeen(heading);
          await scrollSeen(dp.locator(".relevant-row:not(.continue-row)").first());
          const hook = await dp.locator(".relevant-row:not(.continue-row) .relevant-hook").first().innerText().catch(() => "");
          if (!hook.trim()) failures.push("Matchmaker related row has no why-it-matters hook for story " + storyId + " at " + viewport.name);
          const relatedPath = "artifacts/wordds-visual-qa/detail-related-" + viewport.name + ".png";
          await dp.screenshot({ path: relatedPath });
          results.screenshots.push(relatedPath);
          results.relatedSectionScreenshots.push({ viewport: viewport.name, captured: true, storyId, relatedCount, hook });
          captured = true;
          break;
        }
        await dp.locator("[data-action=back]").click();
        await dp.locator(".story-row").first().waitFor({ state: "visible" });
      }
      if (!captured) {
        results.relatedSectionScreenshots.push({ viewport: viewport.name, captured: false, checkedStories: candidateIds.length });
        // A related story may fall just outside one viewport's feed slice. The
        // aggregate mobile assertion below requires at least one real capture.
      }
    }
    await dc.close();
  }
  if (!results.relatedSectionScreenshots.some(item => item.captured === true && item.relatedCount > 0)) {
    failures.push("No persisted Matchmaker related section found in any mobile viewport");
  }

  {
    const auditContext = await browser.newContext({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 1 });
    await auditContext.addInitScript(api => { localStorage.setItem("bn.api", api); localStorage.setItem("wordds.feedprefs.v1", JSON.stringify({version:1,onboardingDismissed:true,theme:"light",feedView:"compact",activePrefId:null,prefs:[]})); }, apiBase);
    const auditPage = await auditContext.newPage();
    await auditPage.goto(baseUrl + "/app", { waitUntil: "domcontentloaded", timeout: 60000 });
    await auditPage.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    const sampleIds = await auditPage.locator(".story-row").evaluateAll(rows => rows.slice(0, 20).map(row => row.dataset.story));
    const relevantSamples = [];
    for (const id of sampleIds) {
      await auditPage.locator('.story-row[data-story="' + id + '"]').click();
      await auditPage.locator(".detail-summary").waitFor({ state: "visible" });
      await auditPage.locator('[data-connections-state="loading"]').waitFor({ state: "detached", timeout: 30000 }).catch(() => {});
      const state = await auditPage.evaluate(() => ({
        heading: [...document.querySelectorAll(".section-title")].some(el => el.textContent.trim() === "Relevant news"),
        rows: document.querySelectorAll(".relevant-row:not(.continue-row)").length
      }));
      relevantSamples.push({ storyId: id, relevantCount: state.rows, headingVisible: state.heading });
      if (state.rows === 0 && state.heading) failures.push("Relevant news heading visible with zero rows for story " + id);
      await auditPage.locator("[data-action=back]").click();
      await auditPage.locator(".story-row").first().waitFor({ state: "visible" });
    }
    results.relevantNewsAudit = { sampleSize: relevantSamples.length, zeroRelevantCount: relevantSamples.filter(x => x.relevantCount === 0).length, stories: relevantSamples };
    await auditContext.close();
  }

  for (const viewport of viewports) {
    const context = await browser.newContext({ viewport: { width: viewport.width, height: viewport.height }, deviceScaleFactor: 1, isMobile: false, hasTouch: viewport.mobile });
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await context.addInitScript((api) => { localStorage.setItem("bn.api", api); localStorage.setItem("wordds.feedprefs.v1", JSON.stringify({version:1,onboardingDismissed:true,theme:"light",feedView:"compact",activePrefId:null,prefs:[]})); }, apiBase);
    const page = await context.newPage();
    // Search-corpus pagination (limit=500 pages) can hit transient Turso/edge 502/503s under concurrent ingestion; the app and the Pages function both retry those, and the search assertions below verify the end state, so a retried corpus-page transient is not counted as a console/API failure.
    const isCorpusPage = url => /\/stories\?limit=500&/.test(url || "");
    const isCorpusTransient = (url, status) => isCorpusPage(url) && (status === 502 || status === 503);
    page.on("console", (msg) => { if (msg.type() === "error" && !isCorpusTransient(msg.location().url, /status of (502|503)/.test(msg.text()) ? 503 : 0)) results.consoleErrors.push({ viewport: viewport.name, message: msg.text(), location: msg.location() }); });
    page.on("response", (response) => { if (response.status() >= 400 && !isCorpusTransient(response.url(), response.status())) results.httpErrors.push({ viewport: viewport.name, status: response.status(), url: response.url(), resourceType: response.request().resourceType() }); });
    page.on("pageerror", (error) => results.consoleErrors.push({ viewport: viewport.name, message: error.message }));
    page.on("requestfailed", (request) => {
      const failure = { viewport: viewport.name, url: request.url(), resourceType: request.resourceType(), error: request.failure()?.errorText || "request failed" };
      // Chromium reports normal lazy-image cancellations as ERR_ABORTED when the test navigates between views.
      // They are not failed loads; real HTTP image failures and currently visible broken images remain asserted below.
      if (failure.error !== "net::ERR_ABORTED") {
        results.failedRequests.push(failure);
        if (request.resourceType() === "image") results.brokenImages.push(failure);
      }
    });
    page.on("response", (response) => {
      const path = new URL(response.url()).pathname;
      if (/^\/(stories|categories|sources)/.test(path) && response.status() >= 400 && !isCorpusTransient(response.url(), response.status())) results.failedApiResponses.push({ viewport: viewport.name, url: response.url(), status: response.status() });
      if (response.request().resourceType() === "image" && response.status() >= 400) results.imageHttpFailures.push({ viewport: viewport.name, url: response.url(), status: response.status() });
    });

    await page.goto(baseUrl + "/app", { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    const layoutAudit = await page.evaluate(() => {
      const root = document.documentElement;
      const selectors = [".app-main", ".feed-layout", ".feed-column", ".story-row", ".story-row>div", ".story-title"];
      return {
        viewportWidth: innerWidth, documentWidth: root.scrollWidth, clientWidth: root.clientWidth,
        horizontalOverflow: root.scrollWidth > root.clientWidth,
        elements: selectors.flatMap(selector => [...document.querySelectorAll(selector)].map(el => ({
          selector, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
          overflows: el.scrollWidth > el.clientWidth
        }))).filter(item => item.overflows),
        excerptStyle: [...document.querySelectorAll(".story-teaser,.story-excerpt")].every(el => {
          const style = getComputedStyle(el);
          return style.overflow === "hidden" && style.textOverflow === "ellipsis" &&
            el.getBoundingClientRect().right <= el.parentElement.getBoundingClientRect().right + 1;
        })
      };
    });
    results.layoutAudit = results.layoutAudit || [];
    results.layoutAudit.push({ viewport: viewport.name, ...layoutAudit });
    if (layoutAudit.horizontalOverflow || layoutAudit.elements.length || !layoutAudit.excerptStyle) failures.push("Feed horizontal overflow/ellipsis containment at " + viewport.name + ": " + JSON.stringify(layoutAudit));
    const firstStory = await page.locator(".story-row").first().locator(".story-title").innerText();
    const searchTerm = firstStory.split(/\s+/).map((x) => x.replace(/[^\p{L}\p{N}]/gu, "")).find((x) => x.length >= 4);
    const partialTerm = searchTerm?.slice(0, 2);
    if (!searchTerm) throw new Error("Could not derive a whole-word search term from the first real story");
    const visibleTabs = await page.locator(".category-tabs [role=tab]").allTextContents();
    const catsResp = await page.request.get(apiBase + "/categories");
    const namedTabCount = catsResp.ok() ? (await catsResp.json()).filter(c => c.slug !== "uncategorized").length : 0;
    if (!namedTabCount || visibleTabs.length !== namedTabCount + 1 || visibleTabs[0] !== "For you") failures.push("Category tab count/order invalid at " + viewport.name);
    results.categoryTabAudit = results.categoryTabAudit || [];
    results.categoryTabAudit.push({ viewport: viewport.name, count: visibleTabs.length, labels: visibleTabs });

    results.viewports.push({ name: viewport.name, firstStory });

    // Mobile filter-sheet screenshot; desktop exposes the category rail in the feed shell.
    if (viewport.mobile) {
      // Header button only: the focus bar carries a second [data-action=filter],
      // which strict-mode locator resolution rejects (master run 52984300422).
      await page.locator("#feedHeaderActions [data-action=filter]").click();
      await page.locator(".sheet").waitFor({ state: "visible" });
      const filterPath = "artifacts/wordds-visual-qa/filter-" + viewport.name + ".png";
      await page.screenshot({ path: filterPath }); results.screenshots.push(filterPath);
      await page.locator("[data-filter-category]").first().check();
      const apply = page.locator("[data-action=apply-filter]");
      await apply.scrollIntoViewIfNeeded();
      const filterHit = await apply.evaluate((el) => { const r=el.getBoundingClientRect(); const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return { visible:r.top>=0&&r.bottom<=innerHeight, hitTarget:hit===el||el.contains(hit), hitClass:hit?.className||"", navIntercepted:!!hit?.closest(".bottom-nav") }; });
      results.sheetLayerAudit.push({ viewport: viewport.name, sheet: "filter", ...filterHit });
      if (!filterHit.visible || !filterHit.hitTarget || filterHit.navIntercepted) failures.push("Filter sheet apply button is obscured at " + viewport.name + ": " + JSON.stringify(filterHit));
      await apply.click();
      await page.locator(".sheet").waitFor({ state: "hidden" });
      await page.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
      const filteredCount = await page.locator(".story-row").count();
      results.filterAudit = results.filterAudit || [];
      results.filterAudit.push({ viewport: viewport.name, selectedCategory: await page.locator(".category-tabs [role=tab]").nth(1).innerText().catch(() => "Business & Economy"), filteredCount, applied: true });
      if (!filteredCount) failures.push("Filter apply returned no stories at " + viewport.name);
    } else if (!(await page.locator(".category-rail").isVisible())) {
      failures.push("Desktop category rail missing at " + viewport.name);
    }

    // Feed screenshot.
    const feedPath = "artifacts/wordds-visual-qa/feed-" + viewport.name + ".png";
    await page.screenshot({ path: feedPath });
    results.screenshots.push(feedPath);
    const imageRow = page.locator(".story-row").filter({ has: page.locator(".story-image") }).first();
    if (await imageRow.count()) {
      const image = imageRow.locator(".story-image");
      const imageRowHandle = await imageRow.elementHandle();
      await image.evaluate(img => { img.removeAttribute("srcset"); img.src = "data:image/png;base64,broken"; });
      await page.waitForFunction(row => row.classList.contains("no-image") && row.querySelector(".story-image")?.hidden, imageRowHandle);
      const missingImageState = await imageRow.evaluate(row => ({
        noImageClass: row.classList.contains("no-image"),
        imageHidden: row.querySelector(".story-image")?.hidden ?? true,
        gridColumns: getComputedStyle(row).gridTemplateColumns
      }));
      results.missingImageAudit = { viewport: viewport.name, ...missingImageState };
      if (!missingImageState.noImageClass || !missingImageState.imageHidden) failures.push("Missing-image row retained image column at " + viewport.name);
      const missingPath = "artifacts/wordds-visual-qa/missing-image-" + viewport.name + ".png";
      await page.screenshot({ path: missingPath }); results.screenshots.push(missingPath);
    }

    // Create a project and capture the list.
    const navProjects = viewport.mobile ? page.locator(".bottom-nav [data-action=projects]") : page.locator(".desktop-nav [data-action=projects]");
    if (viewport.mobile) results.navDiagnostics.push(await page.evaluate(() => {
      const nav = document.querySelector(".bottom-nav");
      const button = nav?.querySelector("[data-action=projects]");
      const rect = button?.getBoundingClientRect();
      const hit = rect ? document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2) : null;
      const style = nav ? getComputedStyle(nav) : null;
      return { viewport: { width: innerWidth, height: innerHeight }, navHidden: nav?.hidden, position: style?.position, zIndex: style?.zIndex, display: style?.display, rect: rect ? { x: rect.x, y: rect.y, width: rect.width, height: rect.height } : null, hitTag: hit?.tagName, hitClass: hit?.className, hitNav: !!hit?.closest(".bottom-nav") };
    }));
    await navProjects.click();
    results.projectsNavClicks.push({ viewport: viewport.name, passed: true });
    await page.locator("#createProject input[name=title]").fill("QA-DELETE");
    const createProjectButton = page.locator("#createProject button");
    const createProjectHit = await createProjectButton.evaluate((el) => { const r=el.getBoundingClientRect(); const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return { hitTarget:hit===el||el.contains(hit), hitClass:hit?.className||"", navIntercepted:!!hit?.closest(".bottom-nav") }; });
    results.sheetLayerAudit.push({ viewport: viewport.name, sheet: "create-project-form", ...createProjectHit });
    if (!createProjectHit.hitTarget || createProjectHit.navIntercepted) failures.push("Create project button is obscured at " + viewport.name);
    await createProjectButton.click();
    await page.locator(".project-row").first().waitFor({ state: "visible" });
    const projectsPath = "artifacts/wordds-visual-qa/projects-" + viewport.name + ".png";
    await page.screenshot({ path: projectsPath });
    results.screenshots.push(projectsPath);

    // Add the longest loaded real story to the created project.
    await page.locator(viewport.mobile ? ".bottom-nav [data-action=feed]" : ".desktop-nav [data-action=feed]").click();
    await page.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    const detailTarget = await page.locator(".story-row").evaluateAll(rows => rows.map(row => ({id:row.dataset.story,chars:row.querySelector(".story-teaser,.story-excerpt")?.innerText.length||0})).sort((a,b)=>b.chars-a.chars)[0]);
    await page.locator('.story-row[data-story="' + detailTarget.id + '"]').click();
    await page.locator("[data-action=add-to-project]").click();
    const addSheetPath = "artifacts/wordds-visual-qa/add-sheet-" + viewport.name + ".png";
    await page.screenshot({ path: addSheetPath }); results.screenshots.push(addSheetPath);
    const createAndAdd = page.locator("#createAndAdd button");
    await page.locator("#createAndAdd input[name=title]").fill("QA-DELETE-ADD");
    const addProjectHit = await createAndAdd.evaluate((el) => { const r=el.getBoundingClientRect(); const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return { visible:r.top>=0&&r.bottom<=innerHeight, hitTarget:hit===el||el.contains(hit), hitClass:hit?.className||"", navIntercepted:!!hit?.closest(".bottom-nav") }; });
    results.sheetLayerAudit.push({ viewport: viewport.name, sheet: "add-to-project", ...addProjectHit });
    if (!addProjectHit.visible || !addProjectHit.hitTarget || addProjectHit.navIntercepted) failures.push("Add-to-project primary button is obscured at " + viewport.name);
    await createAndAdd.click();
    await page.locator(".sheet").waitFor({ state: "hidden" });
    await page.locator("[data-action=back]").click();
    await navProjects.click();
    await page.locator(".project-row").first().click();
    await page.locator("#noteForm input[name=note]").fill("Visual QA note");
    await page.locator("#noteForm button").click();
    await page.locator(".note-row").first().waitFor({ state: "visible" });

    // Add a second existing feed story through the project picker.
    await page.locator("[data-action=add-news]").click();
    const projectIdBeforeAdd = await page.locator(".project-column .page-title").innerText();
    const projectStoryIdsBeforeAdd = await page.locator(".project-story").evaluateAll(rows => rows.map(row => row.dataset.story));
    const existingProjectStoryIds = new Set(projectStoryIdsBeforeAdd);
    const nextStory = await page.locator("[data-action=add-news-story]").evaluateAll((rows, existingIds) => {
      const row = rows.find(el => el.dataset.story && !existingIds.includes(el.dataset.story));
      return row ? { id: row.dataset.story, headline: row.querySelector("label")?.innerText || row.innerText } : null;
    }, [...existingProjectStoryIds]);
    if (!nextStory) throw new Error("Add-news sheet has no distinct story not already in QA-DELETE project");
    const nextStoryId = nextStory.id;
    const addNewsPrimary = page.locator('[data-action=add-news-story][data-story="' + nextStoryId + '"]');
    const addNewsHit = await addNewsPrimary.evaluate((el) => { const r=el.getBoundingClientRect(); const hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2); return { visible:r.top>=0&&r.bottom<=innerHeight, hitTarget:hit===el||el.contains(hit), hitTag:hit?.tagName||"", hitText:hit?.innerText||"", hitClass:hit?.className||"", navIntercepted:!!hit?.closest(".bottom-nav") }; });
    const beforeAddScreenshot = "artifacts/wordds-visual-qa/add-news-before-" + viewport.name + ".png";
    await page.screenshot({ path: beforeAddScreenshot }); results.screenshots.push(beforeAddScreenshot);
    const beforeAddStore = await page.evaluate(() => ({ raw: localStorage.getItem("wordds.store.v1"), parsed: JSON.parse(localStorage.getItem("wordds.store.v1") || "null") }));
    const addNewsDiagnostic = { viewport: viewport.name, projectTitle: projectIdBeforeAdd, selectedStoryId: nextStoryId, selectedHeadline: nextStory.headline, projectStoryIdsBeforeAdd, hitTest: addNewsHit, localStorageBefore: beforeAddStore.raw };
    results.addNewsDiagnostics = results.addNewsDiagnostics || [];
    results.addNewsDiagnostics.push(addNewsDiagnostic);
    results.sheetLayerAudit.push({ viewport: viewport.name, sheet: "add-news", ...addNewsHit });
    if (!addNewsHit.visible || !addNewsHit.hitTarget || addNewsHit.navIntercepted) failures.push("Add-news action is obscured at " + viewport.name);
    await addNewsPrimary.click();
    const sheetStateAfterTap = await page.locator(".sheet").count();
    const localStorageAfterTap = await page.evaluate(() => ({ raw: localStorage.getItem("wordds.store.v1"), parsed: JSON.parse(localStorage.getItem("wordds.store.v1") || "null") }));
    const afterTapScreenshot = "artifacts/wordds-visual-qa/add-news-after-tap-" + viewport.name + ".png";
    await page.screenshot({ path: afterTapScreenshot }); results.screenshots.push(afterTapScreenshot);
    addNewsDiagnostic.sheetCountAfterTap = sheetStateAfterTap;
    addNewsDiagnostic.localStorageAfterTap = localStorageAfterTap.raw;
    addNewsDiagnostic.projectStoryIdsAfterTap = (localStorageAfterTap.parsed?.projectStories || []).filter(row => row.projectId === (localStorageAfterTap.parsed?.projects || []).find(p => p.title === projectIdBeforeAdd)?.id).map(row => String(row.storyId));
    await page.locator(".sheet").waitFor({ state: "hidden" });
    await page.locator("[data-action=back]").click();
    await navProjects.click();
    await page.locator(".project-row").first().click();
    await page.locator('.project-story[data-story="' + nextStoryId + '"]').waitFor({ state: "visible", timeout: 30000 });
    const projectDomAfterAdd = await page.evaluate(() => ({ count: document.querySelectorAll(".project-story").length, rows: [...document.querySelectorAll(".project-story")].map(row => ({ id: row.dataset.story, text: row.innerText })), store: localStorage.getItem("wordds.store.v1") }));
    addNewsDiagnostic.projectDomAfterNavigation = projectDomAfterAdd;
    const afterAddScreenshot = "artifacts/wordds-visual-qa/add-news-after-project-" + viewport.name + ".png";
    await page.screenshot({ path: afterAddScreenshot }); results.screenshots.push(afterAddScreenshot);
    if (!projectDomAfterAdd.rows.some(row => String(row.id) === String(nextStoryId))) {
      failures.push("Add-news selected story " + nextStoryId + " did not appear in project DOM; diagnostic=" + JSON.stringify(addNewsDiagnostic));
    }
    const projectPath = "artifacts/wordds-visual-qa/project-" + viewport.name + ".png";
    await page.screenshot({ path: projectPath }); results.screenshots.push(projectPath);
    await page.locator("[data-action=copy-prompt]").click();
    await page.locator("[data-action=copy-prompt]").getByText("Copied, paste in any AI").waitFor({ state: "visible" });
    const copiedText = await page.locator("[data-action=copy-prompt]").innerText();
    if (!copiedText.includes("Copied, paste in any AI")) failures.push("Copy prompt confirmation missing at " + viewport.name);
    const copiedPath = "artifacts/wordds-visual-qa/project-copied-" + viewport.name + ".png";
    await page.screenshot({ path: copiedPath }); results.screenshots.push(copiedPath);
    await page.locator("[data-action=back]").click();

    // Search navigation from Projects: blank state must remain blank below the pill.
    const navSearch = viewport.mobile ? page.locator(".bottom-nav [data-action=search]") : page.locator(".desktop-nav [data-action=search]");
    await navSearch.click();
    await page.locator("#searchInput").waitFor({ state: "visible" });
    await page.locator("#toast").waitFor({ state: "hidden", timeout: 5000 });
    if (await page.locator(".search-hint,.search-count,.no-results,.story-row").count()) failures.push("Empty search state is not blank at " + viewport.name);
    const emptySearchPath = "artifacts/wordds-visual-qa/search-empty-" + viewport.name + ".png";
    await page.screenshot({ path: emptySearchPath }); results.screenshots.push(emptySearchPath);
    await page.locator("#searchInput").fill(partialTerm);
    await page.locator(".search-hint").waitFor({ state: "visible" });
    if ((await page.locator(".search-hint").innerText()) !== "Keep typing. Search starts at 3 characters.") failures.push("Incomplete search query hint incorrect at " + viewport.name);
    const partialResultCount = await page.locator(".story-row").count();
    if (partialResultCount !== 0) failures.push("Incomplete two-character query unexpectedly returned story rows at " + viewport.name);
    await page.locator("#searchInput").fill(searchTerm);
    await page.locator(".story-row").first().waitFor({ state: "visible", timeout: 60000 });
    const matchingResultCount = await page.locator(".story-row").count();
    results.searchAudit = results.searchAudit || [];
    results.searchAudit.push({ viewport: viewport.name, matchingQuery: searchTerm, partialQuery: partialTerm, matchingResultCount, partialResultCount });
    const resultsPath = "artifacts/wordds-visual-qa/search-" + viewport.name + ".png";
    await page.screenshot({ path: resultsPath }); results.screenshots.push(resultsPath);
    await page.locator("#searchInput").fill("zzqworddsnotfound");
    await page.locator(".no-results").waitFor({ state: "visible" });
    const noResultsPath = "artifacts/wordds-visual-qa/search-no-results-" + viewport.name + ".png";
    await page.screenshot({ path: noResultsPath }); results.screenshots.push(noResultsPath);
    if (!(await page.locator(".no-results").innerText()).includes('No stories match "zzqworddsnotfound"')) failures.push("Search no-results copy incorrect at " + viewport.name);
    await page.locator("[data-action=clear-search]").click();
    if ((await page.locator("#searchInput").inputValue()) !== "") failures.push("Clear search did not reset query at " + viewport.name);
    if (await page.locator(".search-hint,.search-count,.no-results,.story-row").count()) failures.push("Cleared search is not blank at " + viewport.name);
    // Search navigation from Feed is also supported.
    await page.locator(viewport.mobile ? ".bottom-nav [data-action=feed]" : ".desktop-nav [data-action=feed]").click();
    await navSearch.click();
    await page.locator("#searchInput").waitFor({ state: "visible" });
    if (await page.locator(".search-hint,.search-count,.no-results,.story-row").count()) failures.push("Feed-to-search navigation did not show blank state at " + viewport.name);
    // Settings is opened from Feed's header action, after returning from Search.
    await page.locator(viewport.mobile ? ".bottom-nav [data-action=feed]" : ".desktop-nav [data-action=feed]").click();
    // Batch 1 intentional change: Settings gains Theme, Feed card view, Saved preferences
    // and Personalize Interests; Batch 2 adds Owner Inbox (6 rows, no saved prefs seeded).
    await page.locator("[data-action=settings]").click();
    await page.locator(".settings-row").first().waitFor({ state: "visible" });
    if (await page.locator(".settings-row").count() !== 6) failures.push("Settings does not contain exactly six rows at " + viewport.name);
    const settingsText = await page.locator(".simple-page").innerText();
    if (!settingsText.includes("Theme") || !settingsText.includes("Feed card view") || !settingsText.includes("Saved preferences") || !settingsText.includes("Personalize Interests") || !settingsText.includes("Owner Inbox") || !settingsText.includes("Report a problem") || !settingsText.includes("About Wordds") || /Financial Status|My notes|System/i.test(settingsText)) failures.push("Settings content mismatch at " + viewport.name);
    const settingsPath = "artifacts/wordds-visual-qa/settings-" + viewport.name + ".png";
    await page.screenshot({ path: settingsPath }); results.screenshots.push(settingsPath);

    // Check visible images and service-worker activation.
    const broken = await page.locator("img:not([hidden])").evaluateAll((imgs) => imgs.filter((img) => img.complete && img.naturalWidth === 0).map((img) => img.src));
    results.brokenImages.push(...broken.map((src) => ({ viewport: viewport.name, src })));
    const sw = await page.evaluate(async () => {
      const reg = await navigator.serviceWorker.getRegistration("/");
      const cacheNames = await caches.keys(); const cache = await caches.open("wordds-shell-v32"); const cachedUrls = (await cache.keys()).map(req => { const u = new URL(req.url); return u.pathname + u.search; }); return { registered: !!reg, active: !!reg?.active, scope: reg?.scope || null, cacheNames, cachedUrls };
    });
    results.serviceWorkers.push({ viewport: viewport.name, ...sw });
    if (!viewport.mobile) {
      const desktopNav = await page.evaluate(() => ({ topNavVisible: getComputedStyle(document.querySelector(".desktop-nav")).display !== "none", bottomNavDisplay: getComputedStyle(document.querySelector(".bottom-nav")).display }));
      results.desktopNavAudit = desktopNav;
      if (!desktopNav.topNavVisible || desktopNav.bottomNavDisplay !== "none") failures.push("Desktop top/bottom navigation visibility invalid at " + viewport.name);
    }
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator(".story-row").first().waitFor({ state: "visible", timeout: 30000 });
    const reloadProof = await page.evaluate(async () => ({
      appHeader: !!document.querySelector(".site-header"),
      storyCount: document.querySelectorAll(".story-row").length,
      cacheNames: await caches.keys(),
      active: !!(await navigator.serviceWorker.getRegistration("/"))?.active
    }));
    results.hardReloads = results.hardReloads || [];
    results.hardReloads.push({ viewport: viewport.name, ...reloadProof });
    if (!reloadProof.appHeader || !reloadProof.storyCount || !reloadProof.active || reloadProof.cacheNames.length !== 1 || reloadProof.cacheNames[0] !== "wordds-shell-v32") failures.push("Hard reload did not retain the v32 production UI/cache at " + viewport.name);
    if (!sw.registered || !sw.active || sw.cacheNames.length !== 1 || sw.cacheNames[0] !== "wordds-shell-v32" || !sw.cachedUrls.includes("/assets/styles.css?v=32") || !sw.cachedUrls.includes("/assets/app.js?v=32") || sw.cachedUrls.some((x) => /redesign\.css|styles\.css\?v=(?:18|20|23|24|25|26|27|28|29|30|31)|app\.js\?v=(?:14|20|23|24|25|26|27|28|29|30|31)/.test(x))) failures.push("Service worker cache version/legacy asset proof failed at " + viewport.name);
    if (results.consoleErrors.some((x) => x.viewport === viewport.name)) failures.push("Browser console errors at " + viewport.name);
    if (results.failedRequests.some((x) => x.viewport === viewport.name)) failures.push("Network request failure at " + viewport.name);
    if (results.failedApiResponses.some((x) => x.viewport === viewport.name)) failures.push("API request failure at " + viewport.name);
    if (results.brokenImages.some((x) => x.viewport === viewport.name) || results.imageHttpFailures.some((x) => x.viewport === viewport.name)) failures.push("Image request failure at " + viewport.name);
    await context.close();
  }
} catch (error) {
  failures.push(error.stack || String(error));
} finally {
  if (browser) await browser.close();
  if (!process.env.BASE_URL) await new Promise((resolveClose) => server.close(resolveClose));
  results.failures = failures;
  await writeFile("artifacts/wordds-visual-qa/results.json", JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
  if (failures.length) process.exitCode = 1;
}
