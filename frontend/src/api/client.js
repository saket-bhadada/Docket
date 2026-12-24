/**
 * PERJURY Backend API & POST SSE Streaming Client.
 *
 * Uses `fetch` + `ReadableStream` because native `EventSource` only supports GET,
 * while PERJURY streams trials over `POST /api/trial/stream`.
 */

const rawEnvBase =
  (typeof import.meta !== "undefined" &&
    import.meta.env &&
    String(import.meta.env.VITE_API_BASE_URL || "").trim()) ||
  "http://127.0.0.1:8000";

export const API_BASE = rawEnvBase.replace(/\/+$/, "");

export function isLocalhostApiOnRemoteHost() {
  if (typeof window === "undefined") return false;
  const host = window.location.hostname;
  const isRemotePage = host !== "localhost" && host !== "127.0.0.1";
  const isLocalApi =
    API_BASE.includes("127.0.0.1") || API_BASE.includes("localhost");
  return isRemotePage && isLocalApi;
}

/**
 * Pure SSE frame splitter tolerant of arbitrary network chunk splits and
 * both `\n\n` and `\r\n\r\n` frame boundaries.
 *
 * @param {string} buffer
 * @returns {{ events: Array<{ event: string, data: string }>, remainder: string }}
 */
export function parseSSEChunk(buffer) {
  if (!buffer) {
    return { events: [], remainder: "" };
  }

  // If a TCP chunk ends right on `\r` before `\n`, hold it for the next chunk
  // so a split `\r\n\r\n` boundary is never corrupted.
  let heldTrailingCR = "";
  let working = String(buffer);
  if (working.endsWith("\r")) {
    heldTrailingCR = "\r";
    working = working.slice(0, -1);
  }

  const normalized = working.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split("\n\n");
  const remainder = (blocks.pop() ?? "") + heldTrailingCR;

  const events = [];
  for (const block of blocks) {
    if (!block.trim()) continue;

    let eventName = "message";
    const dataLines = [];

    for (const line of block.split("\n")) {
      if (!line || line.startsWith(":")) {
        // Ignore SSE heartbeat / comment lines
        continue;
      }
      if (line.startsWith("event:")) {
        eventName = line.slice(6).replace(/^ /, "").trim() || "message";
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).replace(/^ /, ""));
      }
    }

    if (dataLines.length > 0) {
      events.push({
        event: eventName,
        data: dataLines.join("\n"),
      });
    }
  }

  return { events, remainder };
}

function formatFastApiDetail(detail, fallbackMessage) {
  if (!detail) return fallbackMessage;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;
        const loc = Array.isArray(item?.loc) ? item.loc.slice(1).join(".") : "";
        const msg = item?.msg || JSON.stringify(item);
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join("; ");
  }
  if (typeof detail === "object") {
    return detail.message || detail.error || JSON.stringify(detail);
  }
  return String(detail);
}

async function parseJsonOrThrow(res, fallbackMessage) {
  if (!res.ok) {
    let errMsg = `${fallbackMessage} (HTTP ${res.status})`;
    try {
      const errJson = await res.json();
      errMsg = formatFastApiDetail(errJson?.detail, errMsg);
    } catch {
      const text = await res.text().catch(() => "");
      if (text) errMsg = text.slice(0, 280);
    }
    const err = new Error(errMsg);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

/**
 * Run a counterfactual "Collapse the Case" re-vote (`POST /api/trial/re-vote`).
 * Always forwards stateless `*_fallback` fields so Render free-tier worker restarts
 * still succeed with HTTP 200.
 *
 * @param {object} payload
 * @returns {Promise<object>} ReVoteResponse
 */
export async function postReVote({
  trial_id,
  removed_exhibit_ids = [],
  reinstated_exhibit_ids = [],
  claim_fallback = null,
  exhibits_fallback = null,
  credibility_fallback = null,
  original_verdict_fallback = null,
}) {
  const res = await fetch(`${API_BASE}/api/trial/re-vote`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      trial_id,
      removed_exhibit_ids,
      reinstated_exhibit_ids,
      claim_fallback,
      exhibits_fallback,
      credibility_fallback,
      original_verdict_fallback,
    }),
  });
  return parseJsonOrThrow(res, "Counterfactual re-vote failed");
}

/**
 * Run an automated leave-one-out / reinstate-one fragility stress test
 * (`POST /api/trial/stress-test`).
 *
 * @param {object} payload
 * @returns {Promise<object>} StressTestResponse
 */
export async function postStressTest({
  trial_id,
  max_exhibits_to_test = 4,
  claim_fallback = null,
  exhibits_fallback = null,
  credibility_fallback = null,
  original_verdict_fallback = null,
}) {
  const res = await fetch(`${API_BASE}/api/trial/stress-test`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      trial_id,
      max_exhibits_to_test,
      claim_fallback,
      exhibits_fallback,
      credibility_fallback,
      original_verdict_fallback,
    }),
  });
  return parseJsonOrThrow(res, "Fragility stress test failed");
}

/**
 * Fetch 50-claim stratified benchmark evaluation results (`GET /api/benchmark`).
 *
 * @returns {Promise<object>}
 */
export async function fetchBenchmark() {
  const res = await fetch(`${API_BASE}/api/benchmark`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  return parseJsonOrThrow(res, "Failed to fetch benchmark data");
}

/**
 * Fetch pre-cached Instant Case File metadata (`GET /api/cases`).
 * @returns {Promise<Array>}
 */
export async function fetchCachedCases() {
  const res = await fetch(`${API_BASE}/api/cases`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch cached cases (HTTP ${res.status})`);
  }
  const body = await res.json();
  return Array.isArray(body?.cases) ? body.cases : [];
}

/**
 * Fetch backend health (`GET /health`).
 * Supports optional AbortSignal and per-attempt timeout so Render cold-start
 * wake-up checks never stall indefinitely on half-open sockets.
 *
 * @param {{ signal?: AbortSignal, timeoutMs?: number }} [options]
 * @returns {Promise<object>}
 */
export async function fetchHealth({ signal, timeoutMs = 12000 } = {}) {
  const controller = new AbortController();
  const onParentAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      controller.abort();
    } else {
      signal.addEventListener("abort", onParentAbort, { once: true });
    }
  }
  const timerId =
    timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null;

  try {
    const res = await fetch(`${API_BASE}/health`, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`Backend health check failed (HTTP ${res.status})`);
    }
    return await res.json();
  } finally {
    if (timerId !== null) {
      clearTimeout(timerId);
    }
    if (signal) {
      signal.removeEventListener("abort", onParentAbort);
    }
  }
}

/**
 * Stream a live or cached courtroom trial over `POST /api/trial/stream`.
 */
export async function streamTrial({
  mode,
  input_text,
  cached_case_id = null,
  signal,
  onEvent,
  onError,
  onComplete,
}) {
  const payload = { mode, input_text };
  if (cached_case_id) {
    payload.cached_case_id = cached_case_id;
  }

  try {
    const res = await fetch(`${API_BASE}/api/trial/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(payload),
      signal,
    });

    if (!res.ok) {
      let errMsg = `Request failed with HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        errMsg = formatFastApiDetail(errJson?.detail, errMsg);
      } catch {
        const text = await res.text().catch(() => "");
        if (text) errMsg = text.slice(0, 280);
      }
      onError?.({
        code: `HTTP_${res.status}`,
        message: errMsg,
        recoverable: res.status < 500,
      });
      return;
    }

    if (!res.body) {
      onError?.({
        code: "EMPTY_STREAM",
        message: "Server did not return a readable SSE stream.",
        recoverable: true,
      });
      return;
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchFrames = (frames) => {
      for (const frame of frames) {
        try {
          const parsedEnvelope = JSON.parse(frame.data);
          const normalizedEnvelope = {
            ...parsedEnvelope,
            event: parsedEnvelope?.event || frame.event,
          };
          onEvent?.(normalizedEnvelope);
        } catch (parseErr) {
          console.warn("Skipped malformed SSE JSON payload:", parseErr, frame);
        }
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        buffer += decoder.decode();
        if (buffer.trim()) {
          const { events } = parseSSEChunk(`${buffer}\n\n`);
          dispatchFrames(events);
        }
        break;
      }

      buffer += decoder.decode(value, { stream: true });
      const { events, remainder } = parseSSEChunk(buffer);
      buffer = remainder;
      if (events.length > 0) {
        dispatchFrames(events);
      }
    }

    onComplete?.();
  } catch (err) {
    if (err?.name === "AbortError" || signal?.aborted) {
      return;
    }
    const message = isLocalhostApiOnRemoteHost()
      ? "Frontend build is still pointing to http://127.0.0.1:8000. Set VITE_API_BASE_URL in Vercel Environment Variables to your Render HTTPS URL and redeploy without build cache."
      : err?.message || "Connection to PERJURY backend interrupted.";
    onError?.({
      code: "NETWORK_ERROR",
      message,
      recoverable: true,
    });
  }
}
