"""Automated End-to-End Production Verifier for PERJURY (Local Dev or Render + Vercel).

Runs all 8 launch-readiness checks and prints ``[PASS]`` / ``[FAIL]`` with clear
diagnostics and exit code 0 (all passed) or 1 (any failure).

Usage:
    # Verify live production deployment (Render + Vercel):
    python backend/scripts/verify_production.py \\
      --backend-url https://your-backend.onrender.com \\
      --frontend-url https://your-app.vercel.app

    # Quick check skipping the 30s live Chatbot Audit trial:
    python backend/scripts/verify_production.py \\
      --backend-url http://127.0.0.1:8000 \\
      --skip-live-trial
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


LIVE_AUDIT_TEST_INPUT = (
    "According to NASA (https://science.nasa.gov/mission/webb/), the James Webb Space Telescope "
    "orbits Earth at an altitude of 540 km just like Hubble and exclusively captures visible-light images."
)


@dataclass
class CheckResult:
    index: int
    name: str
    status: str  # "PASS" | "FAIL" | "SKIP"
    detail: str


def _parse_sse_buffer(buffer: str) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """Incremental SSE frame parser supporting both ``\\n\\n`` and ``\\r\\n\\r\\n``."""
    normalized = buffer.replace("\r\n", "\n")
    blocks = normalized.split("\n\n")
    remainder = blocks.pop() if blocks else ""

    parsed: list[tuple[str, dict[str, Any]]] = []
    for block in blocks:
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip() or "message"
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].lstrip())
        if data_lines:
            payload = json.loads("\n".join(data_lines))
            parsed.append((payload.get("event") or event_name, payload))
    return parsed, remainder


async def _stream_sse_trial(
    client: httpx.AsyncClient,
    payload: dict[str, Any],
    timeout_s: float,
) -> tuple[int, httpx.Headers, list[tuple[str, dict[str, Any]]], float]:
    t0 = time.perf_counter()
    frames: list[tuple[str, dict[str, Any]]] = []
    buffer = ""

    async with client.stream(
        "POST",
        "/api/trial/stream",
        json=payload,
        headers={"Accept": "text/event-stream"},
        timeout=timeout_s,
    ) as resp:
        status_code = resp.status_code
        headers = resp.headers
        if status_code != 200:
            body_preview = (await resp.aread()).decode("utf-8", errors="replace")[:240]
            raise RuntimeError(f"HTTP {status_code}: {body_preview}")

        async for chunk in resp.aiter_text():
            if time.perf_counter() - t0 > timeout_s:
                raise TimeoutError(f"SSE stream exceeded {timeout_s:.1f}s budget")
            buffer += chunk
            batch, buffer = _parse_sse_buffer(buffer)
            frames.extend(batch)

        if buffer.strip():
            batch, _ = _parse_sse_buffer(buffer + "\n\n")
            frames.extend(batch)

    elapsed_s = time.perf_counter() - t0
    return status_code, headers, frames, elapsed_s


async def _fetch_health_with_cold_start_warmup(
    client: httpx.AsyncClient,
    max_attempts: int = 7,
    retry_delay_s: float = 4.0,
) -> httpx.Response:
    """Allow Render free-tier cold start (~25-50s) to wake on Check #1."""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            resp = await client.get("/health", timeout=15.0)
            if resp.status_code < 500:
                return resp
            last_exc = RuntimeError(f"HTTP {resp.status_code}")
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc

        if attempt + 1 < max_attempts:
            print(f"  ... backend waking up (attempt {attempt + 1}/{max_attempts}), retrying in {retry_delay_s:.0f}s ...")
            await asyncio.sleep(retry_delay_s)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Health check exhausted retries")


async def run_production_verification(
    backend_url: str = "http://127.0.0.1:8000",
    frontend_url: str | None = None,
    skip_live_trial: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    warmup_retries: int = 7,
) -> tuple[bool, list[CheckResult]]:
    clean_backend = backend_url.strip().rstrip("/")
    clean_frontend = frontend_url.strip().rstrip("/") if frontend_url else None

    results: list[CheckResult] = []

    def record(idx: int, name: str, status: str, detail: str) -> None:
        results.append(CheckResult(idx, name, status, detail))
        print(f"[{status}] {idx}. {name} — {detail}")

    replayed_trial_id: str | None = None
    replayed_claim: str = (
        "A major study proved that drinking 4 cups of coffee a day causes a 30% reduction in all-cause mortality."
    )
    replayed_exhibits: list[dict[str, Any]] = []
    replayed_credibility: dict[str, Any] | None = None
    replayed_ruling: dict[str, Any] | None = None

    async with httpx.AsyncClient(
        base_url=clean_backend,
        transport=transport,
        timeout=45.0,
        follow_redirects=True,
    ) as client:
        # ------------------------------------------------------------------
        # 1. Health & Keys Check
        # ------------------------------------------------------------------
        try:
            resp = await _fetch_health_with_cold_start_warmup(
                client, max_attempts=max(1, warmup_retries)
            )
            body = resp.json() if resp.status_code == 200 else {}
            keys = body.get("keys_configured") or {}
            groq_ok = keys.get("groq") is True
            openrouter_ok = keys.get("openrouter") is True
            cached_count = body.get("cached_cases")

            problems: list[str] = []
            if resp.status_code != 200:
                problems.append(f"HTTP {resp.status_code}")
            if body.get("status") != "ok":
                problems.append(f"status={body.get('status')!r}")
            if not groq_ok:
                problems.append("groq=false (GROQ_API_KEY missing)")
            if not openrouter_ok:
                problems.append("openrouter=false (OPENROUTER_API_KEY missing)")
            if cached_count != 3:
                problems.append(f"cached_cases={cached_count!r} (expected 3)")

            if problems:
                record(1, "Health & Keys Check", "FAIL", "; ".join(problems))
            else:
                record(
                    1,
                    "Health & Keys Check",
                    "PASS",
                    f"HTTP 200, status='ok', groq=true, openrouter=true, cached_cases={cached_count}",
                )
        except Exception as exc:  # noqa: BLE001
            record(1, "Health & Keys Check", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 2. CORS Preflight Check
        # ------------------------------------------------------------------
        if clean_frontend:
            try:
                opt = await client.options(
                    "/api/trial/stream",
                    headers={
                        "Origin": clean_frontend,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                acao = opt.headers.get("access-control-allow-origin", "")
                if opt.status_code in (200, 204) and acao in (clean_frontend, "*"):
                    record(
                        2,
                        "CORS Preflight Check",
                        "PASS",
                        f"Origin {clean_frontend} -> access-control-allow-origin='{acao}'",
                    )
                else:
                    record(
                        2,
                        "CORS Preflight Check",
                        "FAIL",
                        f"HTTP {opt.status_code}, access-control-allow-origin={acao!r} (expected {clean_frontend!r})",
                    )
            except Exception as exc:  # noqa: BLE001
                record(2, "CORS Preflight Check", "FAIL", f"{type(exc).__name__}: {exc}")
        else:
            # Verify default Vercel preview regex when --frontend-url is omitted
            default_origin = "https://perjury-verify.vercel.app"
            try:
                opt = await client.options(
                    "/api/trial/stream",
                    headers={
                        "Origin": default_origin,
                        "Access-Control-Request-Method": "POST",
                        "Access-Control-Request-Headers": "content-type",
                    },
                )
                acao = opt.headers.get("access-control-allow-origin", "")
                if opt.status_code in (200, 204) and acao in (default_origin, "*"):
                    record(
                        2,
                        "CORS Preflight Check",
                        "PASS",
                        f"Default Vercel origin {default_origin} allowed ('{acao}')",
                    )
                else:
                    record(
                        2,
                        "CORS Preflight Check",
                        "FAIL",
                        f"HTTP {opt.status_code}, access-control-allow-origin={acao!r}",
                    )
            except Exception as exc:  # noqa: BLE001
                record(2, "CORS Preflight Check", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 3. Instant Cases Endpoint
        # ------------------------------------------------------------------
        try:
            cases_resp = await client.get("/api/cases")
            cbody = cases_resp.json() if cases_resp.status_code == 200 else {}
            cases = cbody.get("cases") if isinstance(cbody, dict) else None
            valid_cases = (
                isinstance(cases, list)
                and len(cases) == 3
                and all(
                    isinstance(c, dict)
                    and c.get("case_id")
                    and c.get("title")
                    and c.get("input_text")
                    and c.get("mode") in ("claim", "chatbot_audit")
                    for c in cases
                )
            )
            if cases_resp.status_code == 200 and valid_cases:
                ids = ", ".join(c["case_id"] for c in cases)
                record(3, "Instant Cases Endpoint", "PASS", f"3 valid cases ({ids})")
            else:
                record(
                    3,
                    "Instant Cases Endpoint",
                    "FAIL",
                    f"HTTP {cases_resp.status_code}, count={len(cases) if isinstance(cases, list) else 'invalid'}",
                )
        except Exception as exc:  # noqa: BLE001
            record(3, "Instant Cases Endpoint", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 4. Benchmark Endpoint
        # ------------------------------------------------------------------
        try:
            bench_resp = await client.get("/api/benchmark")
            bbody = bench_resp.json() if bench_resp.status_code == 200 else {}
            bstatus = bbody.get("status")
            if bench_resp.status_code == 200 and bstatus in ("ready", "pending"):
                extra = (
                    f"evaluated={bbody.get('total_evaluated')}"
                    if bstatus == "ready"
                    else f"claims_count={bbody.get('claims_count')}"
                )
                record(4, "Benchmark Endpoint", "PASS", f"HTTP 200, status='{bstatus}' ({extra})")
            else:
                record(
                    4,
                    "Benchmark Endpoint",
                    "FAIL",
                    f"HTTP {bench_resp.status_code}, status={bstatus!r}",
                )
        except Exception as exc:  # noqa: BLE001
            record(4, "Benchmark Endpoint", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 5. Cached Case SSE Replay
        # ------------------------------------------------------------------
        try:
            _, headers, frames, elapsed_s = await _stream_sse_trial(
                client,
                {
                    "mode": "claim",
                    "input_text": replayed_claim,
                    "cached_case_id": "case_1_coffee_context",
                },
                timeout_s=10.0,
            )
            ctype = headers.get("content-type", "")
            x_accel = headers.get("x-accel-buffering", "")
            names = [name for name, _ in frames]

            for ename, env in frames:
                data = env.get("data") or {}
                if ename == "trial_started":
                    replayed_trial_id = env.get("trial_id") or data.get("trial_id")
                    replayed_claim = data.get("input_text") or replayed_claim
                elif ename in ("exhibit_admitted", "objection_strike") and isinstance(
                    data.get("exhibit"), dict
                ):
                    replayed_exhibits.append(data["exhibit"])
                elif ename == "verdict_reached":
                    replayed_ruling = data.get("ruling")
                    replayed_credibility = data.get("credibility")

            checks_ok = (
                ctype.startswith("text/event-stream")
                and x_accel.lower() == "no"
                and elapsed_s < 10.0
                and bool(names)
                and names[0] == "trial_started"
                and names[-1] == "verdict_reached"
                and bool(replayed_trial_id)
                and len(replayed_exhibits) >= 2
                and isinstance(replayed_credibility, dict)
                and isinstance(replayed_ruling, dict)
            )
            if checks_ok:
                record(
                    5,
                    "Cached Case SSE Replay",
                    "PASS",
                    f"{len(frames)} SSE events in {elapsed_s:.2f}s, X-Accel-Buffering='no', "
                    f"trial_id={replayed_trial_id}, exhibits={len(replayed_exhibits)}, "
                    f"verdict={replayed_ruling.get('final_verdict')}",
                )
            else:
                record(
                    5,
                    "Cached Case SSE Replay",
                    "FAIL",
                    f"ctype={ctype!r}, X-Accel-Buffering={x_accel!r}, elapsed={elapsed_s:.2f}s, "
                    f"events={names[0] if names else None}..{names[-1] if names else None}, "
                    f"exhibits={len(replayed_exhibits)}",
                )
        except Exception as exc:  # noqa: BLE001
            record(5, "Cached Case SSE Replay", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 6. Live Counterfactual Re-Vote + Stateless Fallback
        # ------------------------------------------------------------------
        if not replayed_trial_id or not replayed_exhibits or not replayed_ruling:
            record(
                6,
                "Live Counterfactual Re-Vote + Stateless Fallback",
                "FAIL",
                "Cannot run: Check #5 did not produce a replayed trial context",
            )
        else:
            try:
                admitted_ids = [
                    ex["exhibit_id"] for ex in replayed_exhibits if ex.get("is_admitted")
                ]
                pull_list = [admitted_ids[0]] if admitted_ids else []
                orig_verdict = str(replayed_ruling.get("final_verdict", "REFUTED"))

                rv_live = await client.post(
                    "/api/trial/re-vote",
                    json={
                        "trial_id": replayed_trial_id,
                        "removed_exhibit_ids": pull_list,
                        "reinstated_exhibit_ids": [],
                    },
                    timeout=35.0,
                )
                rv_fallback = await client.post(
                    "/api/trial/re-vote",
                    json={
                        "trial_id": "tr_render_restart_test",
                        "removed_exhibit_ids": pull_list,
                        "reinstated_exhibit_ids": [],
                        "claim_fallback": replayed_claim,
                        "exhibits_fallback": replayed_exhibits,
                        "credibility_fallback": replayed_credibility,
                        "original_verdict_fallback": orig_verdict,
                    },
                    timeout=35.0,
                )

                if rv_live.status_code == 200 and rv_fallback.status_code == 200:
                    j1 = rv_live.json()
                    j2 = rv_fallback.json()
                    record(
                        6,
                        "Live Counterfactual Re-Vote + Stateless Fallback",
                        "PASS",
                        f"in-RAM 200 (new={j1['new_ruling']['final_verdict']}), "
                        f"stateless fallback 200 (new={j2['new_ruling']['final_verdict']})",
                    )
                else:
                    record(
                        6,
                        "Live Counterfactual Re-Vote + Stateless Fallback",
                        "FAIL",
                        f"in-RAM HTTP {rv_live.status_code}, fallback HTTP {rv_fallback.status_code}",
                    )
            except Exception as exc:  # noqa: BLE001
                record(
                    6,
                    "Live Counterfactual Re-Vote + Stateless Fallback",
                    "FAIL",
                    f"{type(exc).__name__}: {exc}",
                )

        # ------------------------------------------------------------------
        # 7. Live Fragility Stress Test
        # ------------------------------------------------------------------
        if not replayed_trial_id or not replayed_exhibits or not replayed_ruling:
            record(
                7,
                "Live Fragility Stress Test",
                "FAIL",
                "Cannot run: Check #5 did not produce a replayed trial context",
            )
        else:
            try:
                st_resp = await client.post(
                    "/api/trial/stress-test",
                    json={
                        "trial_id": replayed_trial_id,
                        "max_exhibits_to_test": 2,
                        "claim_fallback": replayed_claim,
                        "exhibits_fallback": replayed_exhibits,
                        "credibility_fallback": replayed_credibility,
                        "original_verdict_fallback": str(
                            replayed_ruling.get("final_verdict", "REFUTED")
                        ),
                    },
                    timeout=45.0,
                )
                sbody = st_resp.json() if st_resp.status_code == 200 else {}
                cls_val = str(sbody.get("classification") or "")
                valid_cls = cls_val.upper().startswith(("ROBUST", "FRAGILE", "INCONCLUSIVE"))
                if st_resp.status_code == 200 and valid_cls:
                    record(
                        7,
                        "Live Fragility Stress Test",
                        "PASS",
                        f"HTTP 200, classification='{cls_val}', tested={len(sbody.get('results', []))}",
                    )
                else:
                    record(
                        7,
                        "Live Fragility Stress Test",
                        "FAIL",
                        f"HTTP {st_resp.status_code}, classification={cls_val!r}",
                    )
            except Exception as exc:  # noqa: BLE001
                record(7, "Live Fragility Stress Test", "FAIL", f"{type(exc).__name__}: {exc}")

        # ------------------------------------------------------------------
        # 8. Live Chatbot Audit Mode Trial
        # ------------------------------------------------------------------
        if skip_live_trial:
            record(8, "Live Chatbot Audit Mode Trial", "SKIP", "Skipped via --skip-live-trial")
        else:
            try:
                _, _, live_frames, live_s = await _stream_sse_trial(
                    client,
                    {
                        "mode": "chatbot_audit",
                        "input_text": LIVE_AUDIT_TEST_INPUT,
                    },
                    timeout_s=45.0,
                )
                lnames = [n for n, _ in live_frames]
                exhibit_count = sum(
                    1 for n in lnames if n in ("exhibit_admitted", "objection_strike")
                )
                juror_count = lnames.count("juror_voted")
                has_disc = "discovery_ready" in lnames
                has_verdict = "verdict_reached" in lnames
                err_frames = [env for n, env in live_frames if n == "trial_error"]

                if (
                    not err_frames
                    and has_disc
                    and exhibit_count >= 2
                    and juror_count == 3
                    and has_verdict
                    and live_s < 45.0
                ):
                    final_v = live_frames[-1][1].get("data", {}).get("ruling", {}).get("final_verdict")
                    record(
                        8,
                        "Live Chatbot Audit Mode Trial",
                        "PASS",
                        f"Completed in {live_s:.1f}s: discovery_ready, {exhibit_count} exhibits, "
                        f"3 juror_voted, verdict='{final_v}'",
                    )
                else:
                    err_note = (
                        f"trial_error={err_frames[0].get('data')}" if err_frames else "incomplete stream"
                    )
                    record(
                        8,
                        "Live Chatbot Audit Mode Trial",
                        "FAIL",
                        f"{err_note} (elapsed={live_s:.1f}s, discovery={has_disc}, "
                        f"exhibits={exhibit_count}, jurors={juror_count}, verdict={has_verdict})",
                    )
            except Exception as exc:  # noqa: BLE001
                record(8, "Live Chatbot Audit Mode Trial", "FAIL", f"{type(exc).__name__}: {exc}")

    passed = sum(1 for r in results if r.status == "PASS")
    failed = sum(1 for r in results if r.status == "FAIL")
    skipped = sum(1 for r in results if r.status == "SKIP")
    print(f"\nSummary: {passed} PASS, {failed} FAIL, {skipped} SKIP")
    return failed == 0, results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Automated 8-check production readiness verifier for PERJURY."
    )
    parser.add_argument(
        "--backend-url",
        type=str,
        default="http://127.0.0.1:8000",
        help="Backend base URL (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--frontend-url",
        type=str,
        default=None,
        help="Frontend Vercel origin URL to verify CORS preflight against",
    )
    parser.add_argument(
        "--skip-live-trial",
        action="store_true",
        help="Skip Check #8 (live 30s Chatbot Audit trial) for rapid verification",
    )
    args = parser.parse_args()
    all_ok, _ = asyncio.run(
        run_production_verification(
            backend_url=args.backend_url,
            frontend_url=args.frontend_url,
            skip_live_trial=args.skip_live_trial,
        )
    )
    raise SystemExit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
