"""Verification Gate 2 — TrialRunner meter math, FastAPI SSE stream, and live smoke test."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
import pytest

import backend.main as main_module
from backend.config import Settings
from backend.models import (
    BailiffStatus,
    BailiffVerdict,
    CredibilityLedger,
    Exhibit,
    RawExhibitSubmission,
    Side,
    SourceDocument,
    TrialMode,
    TrialRequest,
    TrialRound,
)
from backend.services.lawyers import CrossExamOutput, LawyerService, OpeningBriefOutput
from backend.services.llm_client import LLMCallResult, LLMClient
from backend.services.trial_runner import (
    TrialRunner,
    apply_exhibit_to_state,
    normalize_claim_input,
)

LIVE = bool(os.getenv("RUN_LIVE_TESTS"))


def _dummy_exhibit(
    exhibit_id: str,
    side: Side,
    tier: BailiffStatus,
    meter_delta: float,
    penalty: int,
    is_admitted: bool,
    is_struck: bool,
) -> Exhibit:
    return Exhibit(
        exhibit_id=exhibit_id,
        side=side,
        round=TrialRound.opening,
        argument="Sample courtroom argument.",
        quote="Sample verbatim quote from primary study.",
        source_id="SRC-1",
        source_url="https://example.org/study",
        source_title="Sample Study",
        bailiff=BailiffVerdict(
            tier=tier,
            fuzzy_match_score=96.0 if tier != BailiffStatus.PERJURY_FABRICATED else 30.0,
            credibility_penalty=penalty,
            meter_delta=meter_delta,
            verification_strength=0.8 if is_admitted else 0.0,
            rationale="Bailiff test rationale.",
        ),
        is_admitted=is_admitted,
        is_struck=is_struck,
    )


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for chunk in raw_body.strip().split("\n\n"):
        if not chunk.strip():
            continue
        lines = chunk.strip().splitlines()
        assert lines[0].startswith("event: ")
        assert lines[1].startswith("data: ")
        evt_name = lines[0][len("event: ") :]
        payload = json.loads(lines[1][len("data: ") :])
        frames.append((evt_name, payload))
    return frames


# ---------------------------------------------------------------------------
# 1. Pure Verdict Meter & Credibility Ledger math
# ---------------------------------------------------------------------------
def test_meter_and_credibility_math() -> None:
    meter = 50.0
    cred = CredibilityLedger()

    # Example 1: Defence ADMITTED (+10.0) -> pulls UP to 60.0
    d_ok = _dummy_exhibit("D-1", Side.defence, BailiffStatus.ADMITTED, 10.0, 0, True, False)
    meter, cred = apply_exhibit_to_state(d_ok, meter, cred)
    assert meter == 60.0
    assert (cred.defence, cred.defence_strikes) == (100, 0)

    # Example 2: Defence PERJURY_FABRICATED (-15.0, penalty -25) -> swings BACKWARD to 45.0
    d_fab = _dummy_exhibit("D-2", Side.defence, BailiffStatus.PERJURY_FABRICATED, -15.0, -25, False, True)
    meter, cred = apply_exhibit_to_state(d_fab, meter, cred)
    assert meter == 45.0
    assert (cred.defence, cred.defence_strikes) == (75, 1)

    # Example 3: Prosecution PERJURY_CONTEXT_AMPUTATION (-12.0, penalty -20) -> swings BACKWARD toward Defence (57.0)
    p_amp = _dummy_exhibit(
        "P-1", Side.prosecution, BailiffStatus.PERJURY_CONTEXT_AMPUTATION, -12.0, -20, False, True
    )
    meter, cred = apply_exhibit_to_state(p_amp, meter, cred)
    assert meter == 57.0
    assert (cred.prosecution, cred.prosecution_strikes) == (80, 1)

    # Prosecution ADMITTED (+11.0) -> pulls DOWN toward 0.0 (46.0)
    p_ok = _dummy_exhibit("P-2", Side.prosecution, BailiffStatus.ADMITTED, 11.0, 0, True, False)
    meter, cred = apply_exhibit_to_state(p_ok, meter, cred)
    assert meter == 46.0
    assert (cred.prosecution, cred.prosecution_strikes) == (80, 1)

    # Tier 3 PERJURY_OVERREACH increments strikes & applies -10 penalty
    p_ovr = _dummy_exhibit("P-3", Side.prosecution, BailiffStatus.PERJURY_OVERREACH, -10.0, -10, True, False)
    meter, cred = apply_exhibit_to_state(p_ovr, meter, cred)
    assert meter == 56.0
    assert (cred.prosecution, cred.prosecution_strikes) == (70, 2)

    # Example 4: INADMISSIBLE_UNREACHABLE -> 0 delta, 0 penalty, does NOT increment strike counters!
    d_unr = _dummy_exhibit("D-3", Side.defence, BailiffStatus.INADMISSIBLE_UNREACHABLE, 0.0, 0, False, True)
    meter, cred = apply_exhibit_to_state(d_unr, meter, cred)
    assert meter == 56.0
    assert (cred.defence, cred.defence_strikes) == (75, 1)

    # Clamping checks: meter clamped to [5.0, 95.0], credibility clamped to [0, 100]
    for _ in range(6):
        meter, cred = apply_exhibit_to_state(d_ok, meter, cred)
    assert meter == 95.0

    for _ in range(12):
        meter, cred = apply_exhibit_to_state(p_ok, meter, cred)
    assert meter == 5.0

    for _ in range(6):
        meter, cred = apply_exhibit_to_state(d_fab, meter, cred)
    assert cred.defence == 0 and cred.defence_strikes == 7


# ---------------------------------------------------------------------------
# 2. FastAPI POST /api/trial/stream SSE wire test (mocked services)
# ---------------------------------------------------------------------------
class _FakeDiscovery:
    async def build_docket(self, query: str, extra_urls: list[str] | None = None) -> dict[str, SourceDocument]:
        return {
            "SRC-1": SourceDocument(
                source_id="SRC-1",
                url="https://cohort.example.org/coffee",
                title="Coffee Cohort Study",
                domain="cohort.example.org",
                cleaned_text=(
                    "Across 400,000 adults followed for 12 years, drinking 3 to 4 cups of coffee daily "
                    "was associated with a 14% lower risk of all-cause mortality. However, this observational "
                    "cohort cannot establish direct causality due to residual lifestyle confounding."
                ),
                fetch_status="ok",
            )
        }

    async def aclose(self) -> None:
        return None


class _FakeLawyers:
    async def generate_opening_briefs(
        self, claim: str, docket: dict[str, SourceDocument], mode: TrialMode = TrialMode.claim
    ) -> tuple[OpeningBriefOutput, OpeningBriefOutput]:
        pros = OpeningBriefOutput(
            thesis="Observational coffee studies cannot establish causal mortality reduction.",
            exhibits=[
                RawExhibitSubmission(
                    argument="The study explicitly disclaims causal inference.",
                    quote="However, this observational cohort cannot establish direct causality due to residual lifestyle confounding.",
                    source_id="SRC-1",
                )
            ],
        )
        defence = OpeningBriefOutput(
            thesis="Large cohort evidence supports reduced mortality among moderate coffee drinkers.",
            exhibits=[
                RawExhibitSubmission(
                    argument="Clinical trial proved 30% causal mortality drop.",
                    quote="Randomized clinical trials proved coffee eliminates 30% of all human deaths.",
                    source_id="SRC-1",
                )
            ],
        )
        return pros, defence

    async def generate_cross_exam(
        self,
        claim: str,
        docket: dict[str, SourceDocument],
        opening_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        mode: TrialMode = TrialMode.claim,
    ) -> tuple[CrossExamOutput | None, CrossExamOutput | None]:
        def_reb = CrossExamOutput(
            rebuttal_thesis="Even accounting for caveats, the 14% inverse association is well documented.",
            exhibit=RawExhibitSubmission(
                argument="Moderate intake showed a 14% lower all-cause mortality risk.",
                quote="drinking 3 to 4 cups of coffee daily was associated with a 14% lower risk of all-cause mortality.",
                source_id="SRC-1",
            ),
        )
        return None, def_reb


class _FakeBailiff:
    async def verify_exhibits(self, submissions: Any, docket: dict[str, SourceDocument]) -> list[Exhibit]:
        out: list[Exhibit] = []
        for ex_id, side, rnd, sub in submissions:
            if "eliminates 30%" in sub.quote:
                out.append(
                    Exhibit(
                        exhibit_id=ex_id,
                        side=side,
                        round=rnd,
                        argument=sub.argument,
                        quote=sub.quote,
                        source_id=sub.source_id,
                        source_url="https://cohort.example.org/coffee",
                        source_title="Coffee Cohort Study",
                        bailiff=BailiffVerdict(
                            tier=BailiffStatus.PERJURY_FABRICATED,
                            fuzzy_match_score=24.5,
                            credibility_penalty=-25,
                            meter_delta=-15.0,
                            verification_strength=0.0,
                            rationale="Fabricated quote not found in SRC-1.",
                        ),
                        is_admitted=False,
                        is_struck=True,
                    )
                )
            else:
                out.append(
                    Exhibit(
                        exhibit_id=ex_id,
                        side=side,
                        round=rnd,
                        argument=sub.argument,
                        quote=sub.quote,
                        source_id=sub.source_id,
                        source_url="https://cohort.example.org/coffee",
                        source_title="Coffee Cohort Study",
                        bailiff=BailiffVerdict(
                            tier=BailiffStatus.ADMITTED,
                            fuzzy_match_score=100.0,
                            credibility_penalty=0,
                            meter_delta=10.0,
                            verification_strength=0.5,
                            rationale="Verified verbatim quote.",
                        ),
                        is_admitted=True,
                        is_struck=False,
                    )
                )
        return out


async def test_sse_endpoint_streaming_mocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fake_runner_factory() -> TrialRunner:
        return TrialRunner(
            discovery=_FakeDiscovery(),  # type: ignore[arg-type]
            lawyers=_FakeLawyers(),  # type: ignore[arg-type]
            bailiff=_FakeBailiff(),  # type: ignore[arg-type]
        )

    monkeypatch.setattr(main_module, "build_trial_runner", _fake_runner_factory)

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        hbody = health.json()
        assert hbody["status"] == "ok" and hbody["service"] == "perjury-backend"
        assert hbody["phase"] >= 2

        resp = await client.post(
            "/api/trial/stream",
            json={
                "mode": "claim",
                "input_text": "Drinking 4 cups of coffee a day reduces all-cause mortality by 30%",
            },
        )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["x-accel-buffering"] == "no"
    assert resp.headers["cache-control"] == "no-cache"

    frames = _parse_sse_frames(resp.text)
    event_names = [name for name, _ in frames]

    assert event_names[0] == "trial_started"
    assert "discovery_ready" in event_names
    assert event_names.count("brief_submitted") == 3  # 2 opening + 1 cross_exam
    assert "exhibit_admitted" in event_names
    assert "objection_strike" in event_names
    assert event_names[-1] == "phase_update"
    assert frames[-1][1]["data"]["phase"] == "deliberation"

    # Verify meter progression: 50 -> P-1 ADMITTED (40) -> D-1 FABRICATED (25) -> D-R1 ADMITTED (35)
    assert frames[-1][1]["data"]["meter_score"] == 35.0
    assert frames[-1][1]["data"]["credibility"]["defence"] == 75
    assert frames[-1][1]["data"]["credibility"]["defence_strikes"] == 1


async def test_short_input_rejected_with_422() -> None:
    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        short_resp = await client.post("/api/trial/stream", json={"mode": "claim", "input_text": "Hi"})
        assert short_resp.status_code == 422

        blank_resp = await client.post("/api/trial/stream", json={"mode": "claim", "input_text": "            "})
        assert blank_resp.status_code == 422


async def test_trial_runner_no_sources_emits_recoverable_error() -> None:
    class _EmptyDiscovery:
        async def build_docket(self, query: str) -> dict[str, SourceDocument]:
            return {
                "SRC-1": SourceDocument(
                    source_id="SRC-1",
                    url="https://paywall.example.com/a",
                    title="Blocked",
                    domain="paywall.example.com",
                    cleaned_text="",
                    fetch_status="paywalled",
                )
            }

        async def aclose(self) -> None:
            return None

    runner = TrialRunner(
        discovery=_EmptyDiscovery(),  # type: ignore[arg-type]
        lawyers=_FakeLawyers(),  # type: ignore[arg-type]
        bailiff=_FakeBailiff(),  # type: ignore[arg-type]
    )
    events = [e async for e in runner.run_trial_stream(TrialRequest(mode=TrialMode.claim, input_text="Test claim"))]
    assert [e.event for e in events] == ["trial_started", "phase_update", "discovery_ready", "trial_error"]
    assert events[-1].data["code"] == "NO_SOURCES"
    assert events[-1].data["recoverable"] is True


async def test_lawyer_service_concurrent_and_graceful_degradation(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = LLMClient(settings=Settings(_env_file=None, groq_api_key="test-groq"))
    call_count = 0

    async def _fake_call_json(role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        nonlocal call_count
        call_count += 1
        if "PROSECUTION COUNSEL" in system_prompt:
            assert role == "prosecution_lawyer"
        else:
            assert role == "defence_lawyer"
        if "PROSECUTION COUNSEL" in system_prompt and "Opening Brief" in user_prompt:
            raise RuntimeError("Simulated upstream LLM outage for prosecution")
        if "Opening Brief" in user_prompt:
            parsed = schema.model_validate(
                {
                    "thesis": "Evidence supports moderate coffee consumption.",
                    "exhibits": [
                        {
                            "argument": "Cohort showed 14% lower risk.",
                            "quote": "drinking 3 to 4 cups of coffee daily was associated with a 14% lower risk",
                            "source_id": "[SRC-1]",
                        },
                        {
                            "argument": "Follow-up spanned 12 years across 400,000 adults.",
                            "quote": "Across 400,000 adults followed for 12 years, drinking 3 to 4 cups",
                            "source_id": "SRC-1",
                        },
                    ],
                }
            )
            return LLMCallResult(parsed, "openai/gpt-oss-120b", "OpenAI GPT-OSS", "groq", False, 20)

        if "PROSECUTION COUNSEL" in system_prompt:
            assert "STRUCK for PERJURY_FABRICATED" in user_prompt
        else:
            assert "OPPOSING COUNSEL (PROSECUTION) CREDIBILITY: 100/100" in user_prompt
        parsed_reb = schema.model_validate(
            {
                "rebuttal_thesis": "Opposing counsel fabricated clinical trial results.",
                "exhibit": {
                    "argument": "Observational design cannot establish causality.",
                    "quote": "this observational cohort cannot establish direct causality due to residual lifestyle confounding",
                    "source_id": "SRC-1",
                },
            }
        )
        return LLMCallResult(parsed_reb, "openai/gpt-oss-120b", "OpenAI GPT-OSS", "groq", False, 18)

    monkeypatch.setattr(llm, "call_json", _fake_call_json)
    svc = LawyerService(llm_client=llm)
    docket = await _FakeDiscovery().build_docket("coffee")

    pros_open, def_open = await svc.generate_opening_briefs("coffee claim", docket)
    assert pros_open.exhibits == []  # Degraded gracefully without crashing
    assert len(def_open.exhibits) == 2
    assert def_open.exhibits[0].source_id == "SRC-1"  # Stripped brackets cleanly

    struck_def = _dummy_exhibit("D-1", Side.defence, BailiffStatus.PERJURY_FABRICATED, -15.0, -25, False, True)
    pros_reb, def_reb = await svc.generate_cross_exam(
        "coffee claim",
        docket,
        [struck_def],
        CredibilityLedger(defence=75, defence_strikes=1),
    )
    assert pros_reb is not None and pros_reb.exhibit.source_id == "SRC-1"
    assert def_reb is not None
    assert call_count == 4


async def test_both_lawyers_failing_emits_lawyer_llm_failed_and_question_norm() -> None:
    # 1. Question normalization checks
    norm1, note1 = normalize_claim_input("Is the earth round or flat?", TrialMode.claim)
    assert norm1 == "The earth is round (not flat)"
    assert note1 is not None and "The earth is round (not flat)" in note1

    norm2, note2 = normalize_claim_input("whether the earth is round or flat", TrialMode.claim)
    assert norm2 == "The earth is round (not flat)"
    assert note2 is not None

    norm3, note3 = normalize_claim_input("Does coffee reduce mortality?", TrialMode.claim)
    assert norm3 == "Does coffee reduce mortality?" and note3 is None

    # 2. Both lawyers failing in Opening emits trial_error(LAWYER_LLM_FAILED) instead of 0-exhibit HUNG JURY
    class _BothFailLawyers:
        async def generate_opening_briefs(
            self, claim: str, docket: dict[str, SourceDocument], mode: TrialMode = TrialMode.claim
        ) -> tuple[OpeningBriefOutput, OpeningBriefOutput]:
            return (
                OpeningBriefOutput(thesis="Failed", exhibits=[], error="rate_limited_429: 8000 TPM exceeded"),
                OpeningBriefOutput(thesis="Failed", exhibits=[], error="rate_limited_429: 8000 TPM exceeded"),
            )

    runner = TrialRunner(
        discovery=_FakeDiscovery(),  # type: ignore[arg-type]
        lawyers=_BothFailLawyers(),  # type: ignore[arg-type]
        bailiff=_FakeBailiff(),  # type: ignore[arg-type]
    )
    events = [
        e
        async for e in runner.run_trial_stream(
            TrialRequest(mode=TrialMode.claim, input_text="Is the earth round or flat?")
        )
    ]
    assert events[0].event == "trial_started"
    assert events[0].data["input_text"] == "The earth is round (not flat)"
    assert any(
        e.event == "phase_update" and "Normalized question into testable claim" in e.data.get("message", "")
        for e in events
    )
    assert events[-1].event == "trial_error"
    assert events[-1].data["code"] == "LAWYER_LLM_FAILED"
    assert "429" in events[-1].data["message"]
    assert events[-1].data["recoverable"] is True


# ---------------------------------------------------------------------------
# 3. Live End-to-End SSE Smoke Test (gated by RUN_LIVE_TESTS=1)
# ---------------------------------------------------------------------------
@pytest.mark.live
@pytest.mark.skipif(not LIVE, reason="set RUN_LIVE_TESTS=1 to run live end-to-end SSE trial smoke test")
async def test_live_sse_trial_stream() -> None:
    runner = TrialRunner()
    req = TrialRequest(
        mode=TrialMode.claim,
        input_text="Drinking 4 cups of coffee a day reduces all-cause mortality by 30%",
    )
    started = time.perf_counter()
    exhibit_events: list[dict[str, Any]] = []

    async for evt in runner.run_trial_stream(req):
        elapsed = time.perf_counter() - started
        print(f"[{elapsed:5.2f}s] {evt.event}: {json.dumps(evt.data)[:160]}")
        if evt.event in ("exhibit_admitted", "objection_strike"):
            exhibit_events.append(evt.data)

    total_elapsed = time.perf_counter() - started
    assert total_elapsed < 40.0
    assert len(exhibit_events) >= 2
