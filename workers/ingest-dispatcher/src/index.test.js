import test from "node:test";
import assert from "node:assert/strict";
import { dispatchNewsUpdate } from "./index.js";

function mockFetch({ queued = [], running = [], dispatchStatus = 204 } = {}) {
  const calls = [];
  const fetchImpl = async (url, token, options = {}) => {
    calls.push({ url, token, options });
    if (url.includes("status=queued")) return Response.json({ workflow_runs: queued });
    if (url.includes("status=in_progress")) return Response.json({ workflow_runs: running });
    return new Response(null, { status: dispatchStatus });
  };
  return { fetchImpl, calls };
}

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

test("fails closed when workflow status cannot be checked", async () => {
  const fetchImpl = async () => new Response("denied", { status: 403 });
  await assert.rejects(() => dispatchNewsUpdate({ GITHUB_TOKEN: "test-secret" }, fetchImpl), /status lookup failed/);
});

test("requires a Worker secret", async () => {
  await assert.rejects(() => dispatchNewsUpdate({}, async () => Response.json({ workflow_runs: [] })), /GITHUB_TOKEN/);
});
