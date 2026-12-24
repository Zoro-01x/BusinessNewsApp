const OWNER = "Zoro-01x";
const REPO = "BusinessNewsApp";
const WORKFLOW = "news-update.yml";
const API = "https://api.github.com";

async function githubRequest(url, token, options = {}) {
  return fetch(url, {
    ...options,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      ...(options.headers || {}),
    },
  });
}

export async function dispatchNewsUpdate(env, fetchImpl = githubRequest) {
  if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN Worker secret is not configured");
  const base = `${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/runs?per_page=100`;
  const [queuedResponse, runningResponse] = await Promise.all([
    fetchImpl(`${base}&status=queued`, env.GITHUB_TOKEN),
    fetchImpl(`${base}&status=in_progress`, env.GITHUB_TOKEN),
  ]);
  if (!queuedResponse.ok || !runningResponse.ok) {
    throw new Error(`GitHub workflow status lookup failed: queued=${queuedResponse.status}, running=${runningResponse.status}`);
  }
  const [queued, running] = await Promise.all([queuedResponse.json(), runningResponse.json()]);
  const active = [...(queued.workflow_runs || []), ...(running.workflow_runs || [])];
  if (active.length) {
    return { action: "skipped", reason: "active_run", active_runs: active.length };
  }
  const response = await fetchImpl(
    `${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    env.GITHUB_TOKEN,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ref: "master" }) },
  );
  if (!response.ok) throw new Error(`GitHub workflow dispatch failed: ${response.status}`);
  return { action: "dispatched", ref: "master" };
}

export default {
  async scheduled(_controller, env, ctx) {
    ctx.waitUntil(dispatchNewsUpdate(env));
  },
  async fetch(_request, env) {
    const result = await dispatchNewsUpdate(env);
    return Response.json(result);
  },
};
