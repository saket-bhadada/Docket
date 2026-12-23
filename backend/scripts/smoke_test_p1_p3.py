import asyncio
import json
import sys
import time
import httpx
from backend.config import get_settings; settings = get_settings()

BASE_URL = "http://localhost:8000"
TEST_CLAIM = (
    "A major study proved that drinking 4 cups of coffee a day causes "
    "a 30% reduction in all-cause mortality."
)


def assert_ok(condition: bool, label: str, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        sys.exit(1)


async def run_smoke() -> None:
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=90.0) as client:
        # 1. Health Check
        r = await client.get("/health")
        assert_ok(r.status_code == 200, "GET /health returns 200", r.text)

        # 2. Validation Check (422 on short claim)
        bad = await client.post("/api/trial/stream", json={"mode": "claim", "input_text": "Hi"})
        assert_ok(
            bad.status_code == 422,
            "Short input rejected with HTTP 422",
            f"got {bad.status_code}: {bad.text[:120]}",
        )

        # 3. Live SSE Trial Stream
        t0 = time.perf_counter()
        first_event_ms = None
        events = []
        trial_id = None
        exhibits = []
        juror_votes = []
        ruling = None
        credibility = None

        print(f"\nStreaming trial for: {TEST_CLAIM!r}\n")
        async with client.stream(
            "POST",
            "/api/trial/stream",
            json={"mode": "claim", "input_text": TEST_CLAIM},
        ) as resp:
            assert_ok(resp.status_code == 200, "POST /api/trial/stream returns 200")
            assert_ok(
                "text/event-stream" in resp.headers.get("content-type", ""),
                "Content-Type is text/event-stream",
            )
            assert_ok(
                resp.headers.get("x-accel-buffering") == "no",
                "X-Accel-Buffering: no header set (Render SSE safe)",
            )

            current_event = None
            async for line in resp.aiter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    current_event = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    payload = json.loads(line.split(":", 1)[1].strip())
                    elapsed = time.perf_counter() - t0
                    if first_event_ms is None:
                        first_event_ms = int(elapsed * 1000)
                    events.append(current_event)
                    trial_id = payload.get("trial_id", trial_id)
                    data = payload.get("data", {})
                    print(f"  t={elapsed:5.2f}s | {current_event}")

                    if current_event == "discovery_ready":
                        srcs = data.get("sources") or []
                        counts: dict[str, int] = {}
                        for s in srcs:
                            st_name = s.get("fetch_status", "unknown")
                            counts[st_name] = counts.get(st_name, 0) + 1
                        breakdown = ", ".join(f"{k}={v}" for k, v in counts.items()) or "none"
                        print(f"           -> sources={len(srcs)} ({breakdown})")
                    elif current_event == "trial_error":
                        print(f"           -> ERROR [{data.get('code')}]: {data.get('message')}")
                    elif current_event in ("exhibit_admitted", "objection_strike"):
                        ex = data["exhibit"]
                        exhibits.append(ex)
                        tier = ex["bailiff"]["tier"]
                        print(
                            f"           -> {ex['exhibit_id']} ({ex['side']}) | {tier} "
                            f"| fuzzy={ex['bailiff']['fuzzy_match_score']} "
                            f"| meter={data['meter_score']}"
                        )
                        # Verify Context Amputation diff offsets if triggered
                        diff = ex["bailiff"].get("context_diff")
                        if diff and diff.get("omitted_start") is not None:
                            s, e = diff["omitted_start"], diff["omitted_end"]
                            assert_ok(
                                0 <= s < e <= len(diff["window_text"]),
                                f"ContextDiff offsets valid on {ex['exhibit_id']}",
                                f"slice={diff['window_text'][s:e][:60]!r}",
                            )
                    elif current_event == "juror_voted":
                        v = data["vote"]
                        juror_votes.append(v)
                        print(
                            f"           -> {v['juror_id']} [{v['model_id']}] "
                            f"fallback={v['used_fallback']} | {v['verdict']} ({v['confidence']})"
                        )
                    elif current_event == "verdict_reached":
                        ruling = data["ruling"]
                        credibility = data["credibility"]

        total_s = time.perf_counter() - t0
        print()
        assert_ok(first_event_ms is not None and first_event_ms < 2500, "First SSE event under 2.5s", f"{first_event_ms}ms")
        assert_ok(total_s < 45.0, "Full trial finished within latency target", f"{total_s:.1f}s")
        assert_ok("trial_started" in events and "discovery_ready" in events, "Discovery & start events emitted")
        assert_ok(len(exhibits) >= 2, "At least 2 exhibits verified", f"count={len(exhibits)}")
        assert_ok(len(juror_votes) == 3, "All 3 blind jurors voted", f"count={len(juror_votes)}")
        assert_ok(ruling is not None, "verdict_reached emitted", f"{ruling['consensus']} -> {ruling['final_verdict']}")

        # 4. TrialStore Fetch
        stored = await client.get(f"/api/trial/{trial_id}")
        assert_ok(stored.status_code == 200, f"GET /api/trial/{trial_id} retrieved from TrialStore")

        # 5. Counterfactual Re-Vote: Pull Top Admitted Exhibit
        admitted = [e for e in exhibits if e["is_admitted"]]
        assert_ok(len(admitted) >= 1, "At least 1 admitted exhibit available for Pull test")
        pull_id = admitted[0]["exhibit_id"]
        rv = await client.post(
            "/api/trial/re-vote",
            json={"trial_id": trial_id, "removed_exhibit_ids": [pull_id]},
        )
        assert_ok(rv.status_code == 200, f"POST /api/trial/re-vote (pull {pull_id}) returns 200")
        rv_data = rv.json()
        print(
            f"           -> flipped={rv_data['verdict_flipped']} | "
            f"meter_shift={rv_data['meter_shift']} | badges={rv_data['badges_awarded']}"
        )

        # 6. Counterfactual Re-Vote: "What If the Lie Passed?" (if any perjury strike occurred)
        perjury_struck = [
            e for e in exhibits
            if e["bailiff"]["tier"] in ("PERJURY_FABRICATED", "PERJURY_CONTEXT_AMPUTATION")
        ]
        if perjury_struck:
            lie_id = perjury_struck[0]["exhibit_id"]
            lie_rv = await client.post(
                "/api/trial/re-vote",
                json={"trial_id": trial_id, "reinstated_exhibit_ids": [lie_id]},
            )
            assert_ok(lie_rv.status_code == 200, f"What-If-Lie-Passed re-vote ({lie_id}) returns 200")
            print(f"           -> lie_rv={lie_rv.json()['badges_awarded']}")
        else:
            print("[INFO] No perjury strike occurred on this live run; run pytest test_phase3.py for deterministic lie-reinstate coverage.")

        # 7. Stateless Fallback Test (simulates Render free-tier memory wipe)
        fb = await client.post(
            "/api/trial/re-vote",
            json={
                "trial_id": "tr_nonexistent_render_restart",
                "removed_exhibit_ids": [pull_id],
                "claim_fallback": TEST_CLAIM,
                "exhibits_fallback": exhibits,
                "credibility_fallback": credibility,
                "original_verdict_fallback": ruling["final_verdict"],
            },
        )
        assert_ok(fb.status_code == 200, "Stateless Render-restart fallback on /re-vote succeeds (HTTP 200)")

        missing = await client.post(
            "/api/trial/re-vote",
            json={"trial_id": "tr_nonexistent_no_fallback", "removed_exhibit_ids": [pull_id]},
        )
        assert_ok(missing.status_code == 404, "Missing trial without fallback returns clean HTTP 404")

        # 8. Automated Fragility Stress Test
        st = await client.post(
            "/api/trial/stress-test",
            json={"trial_id": trial_id, "max_exhibits_to_test": 3},
        )
        assert_ok(st.status_code == 200, "POST /api/trial/stress-test returns 200")
        st_data = st.json()
        assert_ok(
            st_data["classification"] in ("ROBUST", "FRAGILE — Single Point of Failure"),
            "Stress test classification valid",
            f"{st_data['classification']} | keystones={st_data['keystone_exhibit_ids']}",
        )

        print("\nALL PHASE 1–3 LIVE SMOKE CHECKS PASSED.")


if __name__ == "__main__":
    asyncio.run(run_smoke())