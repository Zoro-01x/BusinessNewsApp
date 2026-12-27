import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const base = process.env.PREVIEW_URL || "https://business-news-app-git-feat-reel-psychology-story-chain-aariv2.vercel.app";
const out = process.env.ARTIFACT_DIR || "artifacts/reel-preview";
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 1 });
page.setDefaultTimeout(30000);

async function openWithRetry(url) {
  let last;
  for (let attempt = 0; attempt < 8; attempt++) {
    try {
      const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 60000 });
      if (response && response.status() < 500) return response;
      last = new Error("Preview returned " + (response?.status() ?? "no response"));
    } catch (error) { last = error; }
    await page.waitForTimeout(10000);
  }
  throw last || new Error("Preview did not become available");
}

await openWithRetry(base);
const feedApiResponse = await page.request.get(new URL("/stories?limit=3", base).toString());
const entryDiagnostics = {
  url: page.url(),
  title: await page.title(),
  bodyText: (await page.locator("body").innerText()).slice(0, 3000),
  feedApiStatus: feedApiResponse.status(),
  feedApiContentType: feedApiResponse.headers()["content-type"] || "",
};
console.log("PREVIEW_ENTRY " + JSON.stringify(entryDiagnostics));

const ids = [24195,24189,24149,24150,24152,24174,24107,24083,23970,23975,23966,23932,23919,23905,23888,23891,23894,23871,23873,23836];
const coverage = [];
for (const id of ids) {
  const response = await page.request.get(new URL("/stories/" + id, base).toString());
  const contentType = response.headers()["content-type"] || "";
  if (!response.ok() || !contentType.toLowerCase().includes("json")) {
    coverage.push({
      id, status: response.status(), content_type: contentType,
      total: null, upstream: null, downstream: null, links: [],
      api_error: !response.ok() ? "http_error" : "non_json_response",
    });
    continue;
  }
  let story;
  try {
    story = await response.json();
  } catch {
    coverage.push({
      id, status: response.status(), content_type: contentType,
      total: null, upstream: null, downstream: null, links: [],
      api_error: "json_parse_error",
    });
    continue;
  }
  const related = story.relevant_news || {};
  const upstream = related.upstream || [];
  const downstream = related.downstream || [];
  coverage.push({
    id, status: response.status(), total: upstream.length + downstream.length,
    upstream: upstream.length, downstream: downstream.length,
    diagnostics: story.relevant_news_meta || {},
    links: [...upstream, ...downstream].map(item => ({
      id: item.id, link_type: item.link_type, direction: item.direction,
      evidence_terms: item.evidence_terms || [], evidence: item.link_evidence || "",
      reason: item.curiosity_reason || "",
    })),
  });
}
fs.writeFileSync(path.join(out, "20-story-chain-coverage.json"), JSON.stringify(coverage, null, 2));

const apiReadable = coverage.filter(item => item.total !== null);
const withChain = apiReadable.filter(item => item.total > 0).length;
const atLeastThree = apiReadable.filter(item => item.total >= 3).length;
const isVercelProtectionPage = /(^|\.)vercel\.com$/i.test(new URL(page.url()).hostname)
  && /\/(?:login|sso-api)(?:[/?#]|$)/i.test(new URL(page.url()).pathname);
const report = {
  preview_url: base,
  detail_story_id: 23905,
  stories_checked: coverage.length,
  stories_api_readable: apiReadable.length,
  stories_api_failed: coverage.length - apiReadable.length,
  stories_with_chain: withChain,
  chain_coverage_percent: apiReadable.length ? Math.round(withChain / apiReadable.length * 100) : null,
  stories_with_at_least_three_links: atLeastThree,
  below_three: apiReadable.filter(item => item.total < 3),
  api_failures: coverage.filter(item => item.total === null),
  screenshot_status: isVercelProtectionPage ? "blocked_by_vercel_auth" : "pending",
  entry_url: page.url(),
  entry_title: entryDiagnostics.title,
  feed_api_status: entryDiagnostics.feedApiStatus,
};
fs.writeFileSync(path.join(out, "20-story-chain-coverage-summary.json"), JSON.stringify(report, null, 2));
console.log("CHAIN_COVERAGE " + JSON.stringify(report, null, 2));

if (isVercelProtectionPage) {
  await browser.close();
  console.error("SCREENSHOTS_BLOCKED: Vercel redirected the preview UI to its login/SSO page. API coverage was still collected; no feed/detail/relevant screenshots are claimed.");
  process.exitCode = 1;
} else {
  await page.locator(".card").first().waitFor({ state: "visible", timeout: 60000 });
  await page.screenshot({ path: path.join(out, "01-feed.png"), fullPage: true });

  const detailUrl = new URL("/?story=23905", base).toString();
  await openWithRetry(detailUrl);
  await page.locator("#storyDetailView").waitFor({ state: "visible", timeout: 60000 });
  await page.screenshot({ path: path.join(out, "02-detail.png"), fullPage: true });
  const relevant = page.locator("#relevantNews");
  await relevant.waitFor({ state: "visible", timeout: 30000 });
  await relevant.screenshot({ path: path.join(out, "03-relevant-news.png") });
  report.screenshot_status = "captured";
  fs.writeFileSync(path.join(out, "20-story-chain-coverage-summary.json"), JSON.stringify(report, null, 2));
  await browser.close();
}
