const GITHUB_API = "https://api.github.com";

function githubHeaders(token) {
  return {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "trading-demo-cron",
    "X-GitHub-Api-Version": "2022-11-28",
  };
}

async function disparaBot(env) {
  const repo = env.GITHUB_REPO || "BastonCodeBro/trading-demo";
  const workflow = env.GITHUB_WORKFLOW || "bot.yml";
  const ref = env.GITHUB_REF || "main";

  if (!env.GITHUB_TOKEN) {
    console.log(JSON.stringify({ event: "missing_token", repo, workflow }));
    return { ok: false, reason: "missing_token" };
  }

  const headers = githubHeaders(env.GITHUB_TOKEN);

  // Evita di accumulare code se un giro e gia in esecuzione o in coda
  try {
    const runsRes = await fetch(
      `${GITHUB_API}/repos/${repo}/actions/workflows/${workflow}/runs?per_page=1`,
      { headers },
    );
    if (runsRes.ok) {
      const runsData = await runsRes.json();
      const ultimo = runsData?.workflow_runs?.[0];
      if (ultimo && (ultimo.status === "in_progress" || ultimo.status === "queued")) {
        console.log(JSON.stringify({ event: "already_running", run_id: ultimo.id, status: ultimo.status }));
        return { ok: true, skipped: "already_running", run_id: ultimo.id };
      }
    }
  } catch (err) {
    console.log(JSON.stringify({ event: "runs_check_warning", message: String(err) }));
  }

  // Avvio diretto via workflow_dispatch
  const dispatchRes = await fetch(
    `${GITHUB_API}/repos/${repo}/actions/workflows/${workflow}/dispatches`,
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ ref }),
    },
  );

  if (dispatchRes.ok) {
    console.log(JSON.stringify({ event: "dispatched", method: "workflow_dispatch", status: dispatchRes.status }));
    return { ok: true, method: "workflow_dispatch" };
  }

  // Fallback per token fine-grained con solo permesso Contents (come quello usato da Streamlit)
  if (dispatchRes.status === 403) {
    const getRes = await fetch(`${GITHUB_API}/repos/${repo}/contents/ping.txt?ref=ordini`, { headers });
    let sha;
    if (getRes.ok) {
      const info = await getRes.json();
      sha = info?.sha;
    }
    const payload = {
      message: "Cron ping",
      content: btoa(`${new Date().toISOString()}\n`),
      branch: "ordini",
      ...(sha ? { sha } : {}),
    };
    const putRes = await fetch(`${GITHUB_API}/repos/${repo}/contents/ping.txt`, {
      method: "PUT",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (putRes.ok) {
      console.log(JSON.stringify({ event: "dispatched", method: "ordini_ping_fallback", status: putRes.status }));
      return { ok: true, method: "ordini_ping_fallback" };
    }
    const putBody = (await putRes.text()).slice(0, 300);
    console.error(JSON.stringify({ event: "error", step: "ordini_ping_fallback", status: putRes.status, body: putBody }));
    throw new Error(`Fallback ordini ping fallito: HTTP ${putRes.status} ${putBody}`);
  }

  const errBody = (await dispatchRes.text()).slice(0, 300);
  console.error(JSON.stringify({ event: "error", step: "workflow_dispatch", status: dispatchRes.status, body: errBody }));
  throw new Error(`Dispatch workflow fallito: HTTP ${dispatchRes.status} ${errBody}`);
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(disparaBot(env));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET" || url.pathname !== "/") {
      return Response.json({ ok: false, error: "Not found" }, { status: 404 });
    }
    return Response.json({
      ok: true,
      worker: "trading-demo-cron",
      repo: env.GITHUB_REPO || "BastonCodeBro/trading-demo",
      workflow: env.GITHUB_WORKFLOW || "bot.yml",
      cron: "*/15 * * * *",
      token_configured: Boolean(env.GITHUB_TOKEN),
      now: new Date().toISOString(),
    });
  },
};
