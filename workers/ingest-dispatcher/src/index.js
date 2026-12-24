const OWNER = "Zoro-01x";
const REPO = "BusinessNewsApp";
const WORKFLOW = "news-update.yml";
const API = "https://api.github.com";

export async function githubRequest(url, token, options = {}) {
  return fetch(url, {
    ...options,
    headers: {
      Accept: "application/vnd.github+json",
      "User-Agent": "wordds-ingest-dispatcher",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      ...(options.headers || {}),
    },
  });
}

async function responseDetails(response) {
  const body = await response.text();
  return { status: response.status, body: body.slice(0, 4000) };
}

function httpError(operation, details) {
  return new Error(`GitHub ${operation} failed (HTTP ${details.status}): ${details.body || "<empty response body>"}`);
}

export async function dispatchNewsUpdate(env, fetchImpl = githubRequest) {
  if (!env.GITHUB_TOKEN) {
    throw new Error("GITHUB_TOKEN Worker secret is not configured");
  }

  const base = `${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/runs?per_page=100`;
  const [queuedResponse, runningResponse] = await Promise.all([
    fetchImpl(`${base}&status=queued`, env.GITHUB_TOKEN),
    fetchImpl(`${base}&status=in_progress`, env.GITHUB_TOKEN),
  ]);

  if (!queuedResponse.ok || !runningResponse.ok) {
    const [queuedDetails, runningDetails] = await Promise.all([
      responseDetails(queuedResponse),
      responseDetails(runningResponse),
    ]);
    const failed = [];
    if (!queuedResponse.ok) failed.push(`queued lookup: HTTP ${queuedDetails.status}; body=${queuedDetails.body}`);
    if (!runningResponse.ok) failed.push(`in-progress lookup: HTTP ${runningDetails.status}; body=${runningDetails.body}`);
    throw new Error(`GitHub workflow status lookup failed: ${failed.join(" | ")}`);
  }

  const [queued, running] = await Promise.all([
    queuedResponse.json(),
    runningResponse.json(),
  ]);
  const active = [...(queued.workflow_runs || []), ...(running.workflow_runs || [])];
  if (active.length) {
    return { action: "skipped", reason: "active_run", active_runs: active.length };
  }

  const response = await fetchImpl(
    `${API}/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    env.GITHUB_TOKEN,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ref: "master" }),
    },
  );

  if (!response.ok) {
    throw httpError("workflow dispatch", await responseDetails(response));
  }
  return { action: "dispatched", ref: "master" };
}

export async function runScheduled(controller, env, ctx, logger = console) {
  const cron = controller?.cron || "unknown";
  const task = dispatchNewsUpdate(env)
    .then((result) => {
      logger.log(JSON.stringify({ event: "dispatcher_success", cron, ...result }));
    })
    .catch((error) => {
      const message = error instanceof Error ? error.message : String(error);
      logger.error(JSON.stringify({
        event: "dispatcher_failure",
        cron,
        error: message,
        errorType: error?.constructor?.name || typeof error,
      }));
    });
  ctx.waitUntil(task);
}

export default {
  async scheduled(controller, env, ctx) {
    await runScheduled(controller, env, ctx);
  },
  async fetch(_request, env) {
    try {
      const result = await dispatchNewsUpdate(env);
      return Response.json(result);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      return Response.json({ error: message }, { status: 502 });
    }
  },
};
