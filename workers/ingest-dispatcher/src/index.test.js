import test from "node:test";
import assert from "node:assert/strict";
import { dispatchNewsUpdate, githubRequest, runScheduled } from "./index.js";

function mockFetch({ queued = [], running = [], dispatchStatus = 204, dispatchBody = "" } = {}) {
  const calls = [];
  const fetchImpl = async (url, token, options = {}) => {
    calls.push({ url, token, options });
    if (url.includes("status=queued")) return Response.json({ workflow_runs: queued });
    if (url.includes("status=in_progress")) return Response.json({ workflow_runs: running });
    return new Response(dispatchBody || null, { status: dispatchStatus });
  };
  return { fetchImpl, calls };
}


test("GitHub API helper sends all required headers", async () => {
  let captured;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    captured = { url, options };
    return Response.json({ workflow_runs: [] });
  };
  try {
    await githubRequest("https://api.github.com/repos/Zoro-01x/BusinessNewsApp/actions/workflows/news-update.yml/runs", "test-secret");
  } finally {
    globalThis.fetch = originalFetch;
  }
  assert.equal(captured.options.headers.Accept, "application/vnd.github+json");
  assert.equal(captured.options.headers["User-Agent"], "wordds-ingest-dispatcher");
  assert.equal(captured.options.headers.Authorization, "Bearer test-secret");
  assert.equal(captured.options.headers["X-GitHub-Api-Version"], "2022-11-28");
});

test("skips dispatch when a queued run exists", async () => {
  const { fetchImpl, calls } = mockFetch({ queued: [{ id: 7, status: "queued" }] });
  const result = await dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl);
  assert.deepEqual(result, { action: "skipped", reason: "active_run", active_runs: 1 });
  assert.equal(calls.length, 2);
});

test("skips dispatch when an in-progress run exists", async () => {
  const { fetchImpl, calls } = mockFetch({ running: [{ id: 8, status: "in_progress" }] });
  const result = await dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl);
  assert.equal(result.action, "skipped");
  assert.equal(calls.length, 2);
});

test("dispatches master when no run is active", async () => {
  const { fetchImpl, calls } = mockFetch();
  const result = await dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl);
  assert.deepEqual(result, { action: "dispatched", ref: "master" });
  assert.equal(calls.length, 3);
  assert.equal(calls[2].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[2].options.body), { ref: "master" });
});

test("includes GitHub status and response body for dispatch failures", async () => {
  const { fetchImpl } = mockFetch({
    dispatchStatus: 403,
    dispatchBody: '{"message":"Resource not accessible by integration"}',
  });
  await assert.rejects(
    () => dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl),
    /HTTP 403.*Resource not accessible by integration/,
  );
});

test("includes status and body when workflow status lookup fails", async () => {
  const fetchImpl = async () => new Response('{"message":"Bad credentials"}', { status: 401 });
  await assert.rejects(
    () => dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl),
    /HTTP 401.*Bad credentials/,
  );
});

test("requires a Worker secret", async () => {
  await assert.rejects(() => dispatchNewsUpdate({}, async () => Response.json({ workflow_runs: [] })), /GITHUB_TOKEN/);
});

test("scheduled handler logs structured success without leaking the token", async () => {
  const logs = [];
  let scheduledTask;
  const ctx = { waitUntil(task) { scheduledTask = task; } };
  const logger = { log(value) { logs.push(value); }, error(value) { logs.push(value); } };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    if (url.includes("status=")) return Response.json({ workflow_runs: [] });
    return new Response(null, { status: 204 });
  };
  try {
    await runScheduled({ cron: "*/5 * * * *" }, { GITHUB_TOKEN: "never-log-this" }, ctx, logger);
    await scheduledTask;
  } finally {
    globalThis.fetch = originalFetch;
  }
  assert.match(logs[0], /dispatcher_success/);
  assert.match(logs[0], /\*\/5 \* \* \* \*/);
  assert.doesNotMatch(logs[0], /never-log-this/);
});

test("scheduled handler catches failures and logs the error instead of rejecting", async () => {
  const logs = [];
  let scheduledTask;
  const ctx = { waitUntil(task) { scheduledTask = task; } };
  const logger = { log(value) { logs.push(value); }, error(value) { logs.push(value); } };
  await runScheduled({ cron: "*/5 * * * *" }, {}, ctx, logger);
  await scheduledTask;
  assert.match(logs[0], /dispatcher_failure/);
  assert.match(logs[0], /GITHUB_TOKEN Worker secret is not configured/);
  assert.doesNotMatch(logs[0], /"error":"\*\/5/);
});
