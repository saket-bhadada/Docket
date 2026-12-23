/**
 * Vercel Serverless Keep-Alive Health Endpoint (`GET /api/health`, `HEAD /api/health`).
 *
 * Keeps the frontend deployment warm and forwards a non-cached keep-alive ping
 * to the configured Render backend (`VITE_API_BASE_URL` or `BACKEND_HEALTH_URL`)
 * so Render's free tier does not spin down during demos.
 */

export default async function handler(req, res) {
  res.setHeader("Cache-Control", "no-store, max-age=0");

  if (req.method === "HEAD") {
    res.status(200).end();
    return;
  }

  const rawBackend =
    process.env.BACKEND_HEALTH_URL || process.env.VITE_API_BASE_URL || "";
  const backendBase = String(rawBackend).trim().replace(/\/+$/, "");

  const isPublicBackend =
    backendBase.startsWith("https://") ||
    (backendBase.startsWith("http://") &&
      !backendBase.includes("127.0.0.1") &&
      !backendBase.includes("localhost"));

  let backendStatus = {
    configured: isPublicBackend,
    reachable: false,
    statusCode: null,
    latencyMs: null,
  };

  if (isPublicBackend) {
    const target = backendBase.endsWith("/health")
      ? backendBase
      : `${backendBase}/health`;
    const started = Date.now();
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 12000);

    try {
      const upstream = await fetch(target, {
        method: "GET",
        headers: { Accept: "application/json", "User-Agent": "PERJURY-KeepAlive/1.0" },
        signal: controller.signal,
      });
      backendStatus = {
        configured: true,
        reachable: upstream.ok,
        statusCode: upstream.status,
        latencyMs: Date.now() - started,
      };
    } catch (err) {
      backendStatus = {
        configured: true,
        reachable: false,
        statusCode: null,
        latencyMs: Date.now() - started,
        error: err?.name === "AbortError" ? "timeout" : String(err?.message || "unreachable"),
      };
    } finally {
      clearTimeout(timeoutId);
    }
  }

  res.status(200).json({
    status: "ok",
    frontend: "alive",
    timestamp: new Date().toISOString(),
    backend: backendStatus,
  });
}
