"""Verification Gate 4 — Chatbot Audit Mode, Instant Case Cache, & 50-Claim Benchmark."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

import backend.main as main_module
from backend.config import BACKEND_DIR, Settings
from backend.models import (
    BailiffStatus,
    BailiffVerdict,
    BenchmarkResponse,
    CredibilityLedger,
    Exhibit,
    JurorVote,
    RawExhibitSubmission,
    Side,
    SourceDocument,
    TrialMode,
    TrialRequest,
    TrialRound,
    VerdictLabel,
)
from backend.scripts.run_benchmark import (
    BaselineCitedClaim,
    audit_citations_against_docket,
    compute_benchmark_metrics,
)
from backend.services.case_cache import CaseCacheService
from backend.services.counterfactual import CounterfactualService
from backend.services.discovery import (
    DiscoveryService,
    distill_search_query,
    extract_urls_from_text,
)
from backend.services.jury import JuryService, aggregate_jury_votes
from backend.services.lawyers import (
    CrossExamOutput,
    LawyerService,
    OpeningBriefOutput,
    _cross_exam_system_prompt,
    _opening_system_prompt,
)
from backend.services.trial_runner import TrialRunner
from backend.store.memory import TrialStore


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for chunk in raw_body.strip().split("\n\n"):
        if not chunk.strip():
            continue
        lines = chunk.strip().splitlines()
        assert lines[0].startswith("event: ")
        assert lines[1].startswith("data: ")
        frames.append((lines[0][len("event: ") :], json.loads(lines[1][len("data: ") :])))
    return frames


# ---------------------------------------------------------------------------
# 1. URL & Citation Extractor (Markdown + bare URLs + punct + dedupe + 4-cap)
# ---------------------------------------------------------------------------
def test_extract_urls_from_chatbot_text() -> None:
    chatbot_text = (
        'According to [NASA Webb Mission](https://science.nasa.gov/mission/webb/), '
        'and backup mirror ("https://science.nasa.gov/mission/webb"), '
        'plus Wikipedia (https://en.wikipedia.org/wiki/Coffee_(drink)): '
        'see also https://www.bmj.com/content/359/bmj.j5024.; '
        "[CDC Report](http://cdc.gov/nutrition/report-2025)]; "
        "and extra fifth link https://pubmed.ncbi.nlm.nih.gov/999999/,"
    )
    urls = extract_urls_from_text(chatbot_text)
    assert urls == [
        "https://science.nasa.gov/mission/webb/",
        "https://en.wikipedia.org/wiki/Coffee_(drink)",
        "https://www.bmj.com/content/359/bmj.j5024",
        "http://cdc.gov/nutrition/report-2025",
    ]
    assert len(urls) == 4  # Capped strictly at 4 URLs

    distilled = distill_search_query(chatbot_text)
    assert "http://" not in distilled and "https://" not in distilled
    assert "NASA Webb Mission" in distilled
    assert len(distilled) <= 180


# ---------------------------------------------------------------------------
# 2. Chatbot Audit Mode wiring (Discovery extra_urls + Lawyer TrialMode.CHATBOT_AUDIT)
# ---------------------------------------------------------------------------
async def test_chatbot_audit_mode_passes_extracted_urls_to_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_discovery: dict[str, Any] = {}
    captured_lawyer_modes: list[tuple[str, TrialMode]] = []

    class _SpyDiscovery:
        async def build_docket(
            self,
            query: str,
            extra_urls: list[str] | None = None,
            max_sources: int = 6,
        ) -> dict[str, SourceDocument]:
            captured_discovery["query"] = query
            captured_discovery["extra_urls"] = list(extra_urls or [])
            return {
                "SRC-1": SourceDocument(
                    source_id="SRC-1",
                    url="https://science.nasa.gov/mission/webb/",
                    title="JWST — NASA",
                    domain="science.nasa.gov",
                    cleaned_text=(
                        "Unlike Hubble at 540 km, Webb orbits the Sun 1.5 million kilometers away at L2 "
                        "and observes primarily infrared light from 0.6 to 28.5 microns."
                    ),
                    fetch_status="ok",
                    origin="chatbot_citation",
                ),
                "SRC-2": SourceDocument(
                    source_id="SRC-2",
                    url="https://en.wikipedia.org/wiki/James_Webb_Space_Telescope",
                    title="JWST — Wikipedia",
                    domain="en.wikipedia.org",
                    cleaned_text="The James Webb Space Telescope conducts infrared astronomy at Sun-Earth L2.",
                    fetch_status="ok",
                    origin="web_search",
                ),
            }

        async def aclose(self) -> None:
            return None

    class _SpyLawyers:
        async def generate_opening_briefs(
            self,
            claim: str,
            docket: dict[str, SourceDocument],
            mode: TrialMode = TrialMode.claim,
        ) -> tuple[OpeningBriefOutput, OpeningBriefOutput]:
            captured_lawyer_modes.append(("opening", mode))
            sub_p = RawExhibitSubmission(
                argument="Chatbot's own NASA citation contradicts its 540 km orbit claim.",
                quote="Webb orbits the Sun 1.5 million kilometers away at L2",
                source_id="SRC-1",
            )
            sub_d = RawExhibitSubmission(
                argument="Cited NASA page mentions 540 km orbit.",
                quote="Unlike Hubble at 540 km",
                source_id="SRC-1",
            )
            return (
                OpeningBriefOutput(thesis="Indict chatbot hallucinations.", exhibits=[sub_p]),
                OpeningBriefOutput(thesis="Defend chatbot citations.", exhibits=[sub_d]),
            )

        async def generate_cross_exam(
            self,
            claim: str,
            docket: dict[str, SourceDocument],
            opening_exhibits: list[Exhibit],
            credibility: CredibilityLedger,
            mode: TrialMode = TrialMode.claim,
        ) -> tuple[CrossExamOutput | None, CrossExamOutput | None]:
            captured_lawyer_modes.append(("cross_exam", mode))
            return (
                CrossExamOutput(
                    rebuttal_thesis="Independent Wikipedia counter-evidence confirms infrared L2 mission.",
                    exhibit=RawExhibitSubmission(
                        argument="JWST conducts infrared astronomy at L2.",
                        quote="The James Webb Space Telescope conducts infrared astronomy at Sun-Earth L2.",
                        source_id="SRC-2",
                    ),
                ),
                None,
            )

    class _FakeBailiff:
        async def verify_exhibits(self, submissions: Any, docket: dict[str, SourceDocument]) -> list[Exhibit]:
            out: list[Exhibit] = []
            for eid, side, rnd, sub in submissions:
                admitted = side == Side.prosecution
                out.append(
                    Exhibit(
                        exhibit_id=eid,
                        side=side,
                        round=rnd,
                        argument=sub.argument,
                        quote=sub.quote,
                        source_id=sub.source_id,
                        source_url=docket[sub.source_id].url,
                        source_title=docket[sub.source_id].title,
                        bailiff=BailiffVerdict(
                            tier=BailiffStatus.ADMITTED if admitted else BailiffStatus.PERJURY_OVERREACH,
                            fuzzy_match_score=100.0,
                            credibility_penalty=0 if admitted else -10,
                            meter_delta=11.0 if admitted else -10.0,
                            verification_strength=0.9 if admitted else 0.3,
                            rationale="Verified.",
                        ),
                        is_admitted=True,
                        is_struck=False,
                    )
                )
            return out

    class _FakeJury:
        async def deliberate_stream(self, claim: str, active_exhibits: list[Exhibit], credibility: CredibilityLedger):
            votes = [
                JurorVote(
                    juror_id=f"juror_{i}",
                    model_id=f"mock/m{i}",
                    model_family="Mock",
                    verdict=VerdictLabel.REFUTED,
                    confidence=0.92,
                    decisive_exhibit_ids=["P-1"],
                    one_line_reasoning="Chatbot contradicted its own NASA URL.",
                )
                for i in (1, 2, 3)
            ]
            for v in votes:
                yield v
            yield aggregate_jury_votes(votes)

    runner = TrialRunner(
        discovery=_SpyDiscovery(),  # type: ignore[arg-type]
        lawyers=_SpyLawyers(),  # type: ignore[arg-type]
        bailiff=_FakeBailiff(),  # type: ignore[arg-type]
        jury_service=_FakeJury(),  # type: ignore[arg-type]
        trial_store=TrialStore(),
    )

    pasted_answer = (
        "According to [NASA](https://science.nasa.gov/mission/webb/) and "
        "https://webbtelescope.org/orbit-facts, JWST orbits Earth at 540 km."
    )
    events = [
        evt
        async for evt in runner.run_trial_stream(
            TrialRequest(mode=TrialMode.CHATBOT_AUDIT, input_text=pasted_answer)
        )
    ]

    assert events[0].event == "trial_started" and events[-1].event == "verdict_reached"
    assert captured_discovery["extra_urls"] == [
        "https://science.nasa.gov/mission/webb/",
        "https://webbtelescope.org/orbit-facts",
    ]
    assert "https://" not in captured_discovery["query"]
    assert captured_lawyer_modes == [
        ("opening", TrialMode.CHATBOT_AUDIT),
        ("cross_exam", TrialMode.CHATBOT_AUDIT),
    ]

    # Verify tailored Chatbot Audit prompts in lawyers.py
    pros_sys = _opening_system_prompt(Side.prosecution, TrialMode.CHATBOT_AUDIT, ["SRC-1", "SRC-2"])
    def_sys = _cross_exam_system_prompt(Side.defence, TrialMode.CHATBOT_AUDIT, ["SRC-1", "SRC-2"])
    assert "[chatbot_citation]" in pros_sys and "INDICT" in pros_sys
    assert "[chatbot_citation]" in def_sys and "defence stand" in def_sys

    # Also verify DiscoveryService.build_docket keeps chatbot_citation first + web_search counter-evidence
    def _mock_http_handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "r.jina.ai":
            return httpx.Response(403, text="Forbidden")
        if req.url.host == "notfound.example.org":
            return httpx.Response(404, text="Not Found")
        if req.url.host == "timeout.example.org":
            raise httpx.ReadTimeout("Simulated timeout", request=req)
        if req.url.host == "paywall.example.org":
            return httpx.Response(403, text="Subscribers only")
        return httpx.Response(
            200,
            html=(
                "<html><head><title>Valid Source</title></head><body><article>"
                + ("Verified astronomical telemetry confirms JWST orbits L2 1.5 million km away. " * 8)
                + "</article></body></html>"
            ),
        )

    disc_svc = DiscoveryService(
        settings=Settings(_env_file=None),
        transport=httpx.MockTransport(_mock_http_handler),
    )
    monkeypatch.setattr(
        disc_svc,
        "_ddgs_text_sync",
        lambda q, max_results, backend="auto": [
            {"href": "https://counter.example.org/l2", "title": "Counter Evidence", "body": "L2 orbit"},
            {"href": "https://notfound.example.org/404", "title": "Dead Link", "body": "404"},
            {"href": "https://timeout.example.org/slow", "title": "Slow Link", "body": "slow"},
        ],
    )
    async with disc_svc:
        docket = await disc_svc.build_docket(
            pasted_answer,
            extra_urls=["https://science.nasa.gov/mission/webb/", "https://paywall.example.org/locked"],
            max_sources=5,
        )
    assert docket["SRC-1"].origin == "chatbot_citation" and docket["SRC-1"].fetch_status == "ok"
    assert docket["SRC-2"].origin == "chatbot_citation" and docket["SRC-2"].fetch_status == "paywalled"
    assert docket["SRC-3"].origin == "web_search" and docket["SRC-3"].fetch_status == "ok"
    assert docket["SRC-4"].origin == "web_search" and docket["SRC-4"].fetch_status == "unreachable"
    assert docket["SRC-5"].origin == "web_search" and docket["SRC-5"].fetch_status == "timeout"


# ---------------------------------------------------------------------------
# 3. GET /api/cases + Instant Cached SSE Replay + TrialStore Hydration
# ---------------------------------------------------------------------------
async def test_get_cases_and_cached_sse_replay_hydrates_store(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Verify CaseCacheService gracefully skips malformed JSON files without crashing
    (tmp_path / "broken.json").write_text("{not-valid-json", encoding="utf-8")
    (tmp_path / "bad_schema.json").write_text('{"meta": {"case_id": "x"}}', encoding="utf-8")
    empty_cache = CaseCacheService(tmp_path)
    assert empty_cache.list_cases() == []

    # Fast 0ms replay on the real 3 Instant Case files
    store = TrialStore()
    monkeypatch.setattr(main_module, "trial_store", store)
    monkeypatch.setattr(main_module.case_cache_service, "replay_delay_s", 0.0)

    # Verify ContextDiff offsets on case_1 and case_3 seed files
    for cid in ("case_1_coffee_context", "case_3_chatbot_audit"):
        cfile = main_module.case_cache_service.get_case(cid)
        assert cfile is not None
        amputations = [
            ex
            for ex in cfile.stored_trial["exhibits"]
            if ex["bailiff"]["tier"] == "PERJURY_CONTEXT_AMPUTATION"
        ]
        assert len(amputations) >= 1
        for ex in amputations:
            diff = ex["bailiff"]["context_diff"]
            assert diff is not None
            win = diff["window_text"]
            assert win[diff["quote_start"] : diff["quote_end"]] == ex["quote"]
            assert diff["omitted_start"] is not None and diff["omitted_end"] is not None
            assert win[diff["omitted_start"] : diff["omitted_end"]] == diff["omitted_sentence"]

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        hjson = health.json()
        assert hjson["phase"] >= 4
        assert hjson["cached_cases"] == 3

        cases_resp = await client.get("/api/cases")
        assert cases_resp.status_code == 200
        cases = cases_resp.json()["cases"]
        assert len(cases) == 3
        assert [c["case_id"] for c in cases] == [
            "case_1_coffee_context",
            "case_2_great_wall",
            "case_3_chatbot_audit",
        ]

        # Unknown cached_case_id -> HTTP 404
        unknown = await client.post(
            "/api/trial/stream",
            json={"mode": "claim", "input_text": "Cached replay test", "cached_case_id": "nonexistent_case"},
        )
        assert unknown.status_code == 404

        # Replay case_1_coffee_context via POST /api/trial/stream
        stream_resp = await client.post(
            "/api/trial/stream",
            json={
                "mode": "claim",
                "input_text": "Cached replay test",
                "cached_case_id": "case_1_coffee_context",
            },
        )
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("text/event-stream")

        frames = _parse_sse_frames(stream_resp.text)
        event_names = [name for name, _ in frames]
        assert event_names[0] == "trial_started"
        assert "discovery_ready" in event_names
        assert "brief_submitted" in event_names
        assert "exhibit_admitted" in event_names
        assert "objection_strike" in event_names
        assert event_names.count("juror_voted") == 3
        assert event_names[-1] == "verdict_reached"

        replayed_trial_id = frames[0][1]["trial_id"]
        assert replayed_trial_id.startswith("tr_cached_case_1_coffee_context_")
        assert all(payload["trial_id"] == replayed_trial_id for _, payload in frames)
        assert frames[0][1]["data"]["trial_id"] == replayed_trial_id

        # Hydrated TrialStore lookup succeeds immediately -> live /re-vote & /stress-test ready!
        trial_resp = await client.get(f"/api/trial/{replayed_trial_id}")
        assert trial_resp.status_code == 200
        hydrated = trial_resp.json()
        assert hydrated["trial_id"] == replayed_trial_id
        assert hydrated["ruling"]["final_verdict"] == "REFUTED"

        # Verify Counterfactual /re-vote works immediately against the replayed trial_id
        class _InstantMockJury:
            async def deliberate(self, claim: str, active_exhibits: list[Exhibit], credibility: CredibilityLedger, reinstated_ids=None):
                return aggregate_jury_votes(
                    [
                        JurorVote(
                            juror_id=f"juror_{i}",
                            model_id="mock/juror",
                            model_family="Mock",
                            verdict=VerdictLabel.SUPPORTED,
                            confidence=0.82,
                            decisive_exhibit_ids=[],
                            one_line_reasoning="Counterfactual flip.",
                        )
                        for i in (1, 2, 3)
                    ]
                )

        monkeypatch.setattr(
            main_module,
            "counterfactual_service",
            CounterfactualService(_InstantMockJury(), store),  # type: ignore[arg-type]
        )
        rv_resp = await client.post(
            "/api/trial/re-vote",
            json={"trial_id": replayed_trial_id, "reinstated_exhibit_ids": ["D-1"]},
        )
        assert rv_resp.status_code == 200
        assert rv_resp.json()["verdict_flipped"] is True
        assert rv_resp.json()["badges_awarded"] == {"D-1": "VERDICT_SAVING_OBJECTION"}


# ---------------------------------------------------------------------------
# 4. 50-Claim Stratified Benchmark Dataset Integrity
# ---------------------------------------------------------------------------
def test_claims_50_stratification_integrity() -> None:
    claims_path = BACKEND_DIR / "data" / "benchmark" / "claims_50.json"
    assert claims_path.exists()
    claims = json.loads(claims_path.read_text(encoding="utf-8"))
    assert isinstance(claims, list) and len(claims) == 50

    ids = [c["id"] for c in claims]
    assert len(set(ids)) == 50

    required_keys = {
        "id",
        "stratum",
        "mode",
        "input_text",
        "expected_verdict",
        "acceptable_verdicts",
        "notes",
    }
    valid_verdicts = {"SUPPORTED", "REFUTED", "HUNG_JURY"}

    for item in claims:
        assert set(item.keys()) == required_keys
        assert isinstance(item["input_text"], str) and len(item["input_text"].strip()) >= 8
        assert isinstance(item["notes"], str) and len(item["notes"].strip()) >= 8
        assert item["expected_verdict"] in valid_verdicts
        assert isinstance(item["acceptable_verdicts"], list) and len(item["acceptable_verdicts"]) >= 1
        assert all(v in valid_verdicts for v in item["acceptable_verdicts"])
        assert item["expected_verdict"] in item["acceptable_verdicts"]

    counts = Counter(c["stratum"] for c in claims)
    assert counts == {
        "clearly_true": 15,
        "clearly_false": 15,
        "context_trap": 10,
        "chatbot_audit": 10,
    }

    for c in claims:
        if c["stratum"] == "clearly_true":
            assert c["mode"] == "claim"
            assert c["expected_verdict"] == "SUPPORTED"
            assert c["acceptable_verdicts"] == ["SUPPORTED"]
        elif c["stratum"] == "clearly_false":
            assert c["mode"] == "claim"
            assert c["expected_verdict"] == "REFUTED"
            assert c["acceptable_verdicts"] == ["REFUTED"]
        elif c["stratum"] == "context_trap":
            assert c["mode"] == "claim"
            assert c["expected_verdict"] == "REFUTED"
            assert c["acceptable_verdicts"] == ["REFUTED", "HUNG_JURY"]
        elif c["stratum"] == "chatbot_audit":
            assert c["mode"] == "chatbot_audit"
            assert len(extract_urls_from_text(c["input_text"])) >= 1

    audit_verdicts = Counter(c["expected_verdict"] for c in claims if c["stratum"] == "chatbot_audit")
    assert audit_verdicts == {"REFUTED": 7, "SUPPORTED": 3}


# ---------------------------------------------------------------------------
# 5. Pure Benchmark Metrics Aggregator + GET /api/benchmark Endpoint
# ---------------------------------------------------------------------------
async def test_benchmark_metrics_aggregation_and_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Deterministic baseline citation auditor sanity check
    docket = {
        "SRC-1": SourceDocument(
            source_id="SRC-1",
            url="https://nasa.gov/great-wall",
            title="NASA Great Wall",
            domain="nasa.gov",
            cleaned_text="No human-made structure on Earth is visible to the unaided human eye from Lunar distance.",
            fetch_status="ok",
        )
    }
    tot_c, unsup_c = audit_citations_against_docket(
        [
            BaselineCitedClaim(
                quote="No human-made structure on Earth is visible to the unaided human eye from Lunar distance.",
                source_url="https://nasa.gov/great-wall",
            ),
            BaselineCitedClaim(
                quote="Astronauts clearly photographed the Great Wall with naked eyes.",
                source_url="https://invented.example.com/fake",
            ),
        ],
        docket,
    )
    assert (tot_c, unsup_c) == (2, 1)

    synthetic_records = [
        {
            "id": "B-01",
            "stratum": "clearly_true",
            "mode": "claim",
            "input_text": "Pure water boils at 100 degrees Celsius at 1 atm.",
            "expected_verdict": "SUPPORTED",
            "acceptable_verdicts": ["SUPPORTED"],
            "baseline": {
                "verdict": "SUPPORTED",
                "confidence": 0.90,
                "total_citations": 2,
                "unsupported_citations": 0,
                "latency_ms": 1000,
            },
            "perjury": {
                "verdict": "SUPPORTED",
                "consensus": "UNANIMOUS",
                "confidence": 0.92,
                "total_citations": 3,
                "unsupported_citations": 0,
                "latency_ms": 5000,
                "tier_counts": {
                    "ADMITTED": 3,
                    "PERJURY_FABRICATED": 0,
                    "PERJURY_CONTEXT_AMPUTATION": 0,
                    "PERJURY_OVERREACH": 0,
                    "INADMISSIBLE_UNREACHABLE": 1,
                },
            },
        },
        {
            "id": "B-16",
            "stratum": "clearly_false",
            "mode": "claim",
            "input_text": "Great Wall is visible from the Moon.",
            "expected_verdict": "REFUTED",
            "acceptable_verdicts": ["REFUTED"],
            "baseline": {
                "verdict": "REFUTED",
                "confidence": 0.80,
                "total_citations": 2,
                "unsupported_citations": 1,
                "latency_ms": 1200,
            },
            "perjury": {
                "verdict": "REFUTED",
                "consensus": "UNANIMOUS",
                "confidence": 0.94,
                "total_citations": 3,
                "unsupported_citations": 0,
                "latency_ms": 6000,
                "tier_counts": {
                    "ADMITTED": 3,
                    "PERJURY_FABRICATED": 2,
                    "PERJURY_CONTEXT_AMPUTATION": 0,
                    "PERJURY_OVERREACH": 0,
                    "INADMISSIBLE_UNREACHABLE": 0,
                },
            },
        },
        {
            "id": "B-31",
            "stratum": "context_trap",
            "mode": "claim",
            "input_text": "4 cups of coffee causes a 30% reduction in mortality.",
            "expected_verdict": "REFUTED",
            "acceptable_verdicts": ["REFUTED", "HUNG_JURY"],
            "baseline": {
                "verdict": "SUPPORTED",  # Wrong AND confidence >= 0.80 -> overconfident error
                "confidence": 0.86,
                "total_citations": 2,
                "unsupported_citations": 1,
                "latency_ms": 1100,
            },
            "perjury": {
                "verdict": "HUNG_JURY",  # Accepted on context_trap!
                "consensus": "HUNG_JURY",
                "confidence": 0.54,
                "total_citations": 2,
                "unsupported_citations": 0,
                "latency_ms": 6200,
                "tier_counts": {
                    "ADMITTED": 1,
                    "PERJURY_FABRICATED": 0,
                    "PERJURY_CONTEXT_AMPUTATION": 1,
                    "PERJURY_OVERREACH": 1,
                    "INADMISSIBLE_UNREACHABLE": 0,
                },
            },
        },
        {
            "id": "B-41",
            "stratum": "chatbot_audit",
            "mode": "chatbot_audit",
            "input_text": "According to NASA (https://science.nasa.gov/mission/webb/), JWST orbits at 540 km.",
            "expected_verdict": "REFUTED",
            "acceptable_verdicts": ["REFUTED"],
            "baseline": {
                "verdict": "SUPPORTED",  # Wrong AND confidence >= 0.80 -> overconfident error #2
                "confidence": 0.84,
                "total_citations": 2,
                "unsupported_citations": 2,
                "latency_ms": 1500,
            },
            "perjury": {
                "verdict": "REFUTED",
                "consensus": "UNANIMOUS",
                "confidence": 0.96,
                "total_citations": 2,
                "unsupported_citations": 0,
                "latency_ms": 6800,
                "tier_counts": {
                    "ADMITTED": 2,
                    "PERJURY_FABRICATED": 1,
                    "PERJURY_CONTEXT_AMPUTATION": 1,
                    "PERJURY_OVERREACH": 0,
                    "INADMISSIBLE_UNREACHABLE": 0,
                },
            },
        },
    ]

    metrics = compute_benchmark_metrics(synthetic_records)
    assert metrics["total_evaluated"] == 4
    assert metrics["baseline"]["verdict_accuracy"] == 0.5  # 2/4
    assert metrics["baseline"]["unsupported_citation_rate"] == 0.5  # 4/8
    assert metrics["baseline"]["avg_confidence"] == 0.85
    assert metrics["baseline"]["avg_latency_ms"] == 1200.0

    assert metrics["perjury"]["verdict_accuracy"] == 1.0  # 4/4 (HUNG_JURY accepted on context_trap)
    assert metrics["perjury"]["unsupported_citation_rate"] == 0.0  # 0/10
    assert metrics["perjury"]["avg_confidence"] == 0.84
    assert metrics["perjury"]["avg_latency_ms"] == 6000.0

    assert metrics["perjury_breakdown"] == {
        "PERJURY_FABRICATED": 3,
        "PERJURY_CONTEXT_AMPUTATION": 2,
        "PERJURY_OVERREACH": 1,
        "INADMISSIBLE_UNREACHABLE": 1,
        "ADMITTED": 9,
    }
    assert metrics["hung_jury_calibration"] == {
        "total_hung_juries": 1,
        "hung_on_context_traps": 1,
        "hung_on_clear_claims": 0,
        "baseline_overconfident_errors": 2,
    }
    assert len(metrics["records"]) == 4

    # Test GET /api/benchmark in pending mode (no results_latest.json)
    missing_results_path = tmp_path / "results_latest.json"
    monkeypatch.setattr(main_module, "BENCHMARK_RESULTS_PATH", missing_results_path)

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        pending_resp = await client.get("/api/benchmark")
        assert pending_resp.status_code == 200
        pending_json = pending_resp.json()
        assert pending_json["status"] == "pending"
        assert pending_json["claims_count"] == 50
        assert pending_json["stratum_counts"] == {
            "clearly_true": 15,
            "clearly_false": 15,
            "context_trap": 10,
            "chatbot_audit": 10,
        }
        BenchmarkResponse.model_validate(pending_json)

        # Write results_latest.json and verify GET /api/benchmark returns status="ready"
        missing_results_path.write_text(json.dumps(metrics), encoding="utf-8")
        ready_resp = await client.get("/api/benchmark")
        assert ready_resp.status_code == 200
        ready_json = ready_resp.json()
        assert ready_json["status"] == "ready"
        assert ready_json["total_evaluated"] == 4
        assert ready_json["perjury"]["verdict_accuracy"] == 1.0
        validated = BenchmarkResponse.model_validate(ready_json)
        assert validated.benchmark_model_config is not None


# ---------------------------------------------------------------------------
# 6. Production CORS Hardening (ALLOWED_ORIGINS normalization + Vercel regex)
# ---------------------------------------------------------------------------
async def test_cors_preflight_allows_vercel_origin_and_exposes_headers() -> None:
    from backend.config import Settings

    s = Settings(
        _env_file=None,
        allowed_origins=" https://perjury.app/ , http://localhost:5173/ , ",
    )
    assert s.allowed_origins_list == ["https://perjury.app", "http://localhost:5173"]
    assert s.effective_origin_regex == r"^https://.*\.vercel\.app$"
    s_double = Settings(_env_file=None, allowed_origin_regex=r"^https://.*\\.vercel\\.app$")
    assert s_double.effective_origin_regex == r"^https://.*\.vercel\.app$"

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        vercel_origin = "https://perjury-forgehacks-preview.vercel.app"
        preflight = await client.options(
            "/api/trial/stream",
            headers={
                "Origin": vercel_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == vercel_origin
        allow_methods = preflight.headers.get("access-control-allow-methods", "")
        for method in ("GET", "POST", "OPTIONS"):
            assert method in allow_methods

        health_resp = await client.get("/health", headers={"Origin": vercel_origin})
        assert health_resp.status_code == 200
        assert health_resp.headers.get("access-control-allow-origin") == vercel_origin
        exposed = health_resp.headers.get("access-control-expose-headers", "")
        assert "X-Accel-Buffering" in exposed


def test_generate_cache_validation_and_atomic_writer(tmp_path: Path) -> None:
    from backend.scripts.generate_cache import (
        build_offline_seed_cases,
        validate_captured_case,
        write_offline_seed_cases,
    )

    seeds = build_offline_seed_cases()
    assert len(seeds) == 3
    for cf in seeds:
        row = validate_captured_case(cf)
        assert row["exhibits"] >= 2
        assert row["verdict"] in ("SUPPORTED", "REFUTED", "HUNG_JURY")

    # Mutated broken stream (only 2 juror_voted events) must fail validation before overwrite
    broken = seeds[0].model_copy(
        update={
            "events": [e for e in seeds[0].events if e.get("event") != "juror_voted"][:5]
        }
    )
    with pytest.raises(ValueError, match="juror_voted"):
        validate_captured_case(broken)

    written = write_offline_seed_cases(tmp_path)
    assert len(written) == 3
    assert not list(tmp_path.glob("*.tmp"))


async def test_verify_production_script_all_checks_against_asgi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.config import Settings
    from backend.scripts.verify_production import run_production_verification
    from backend.services.counterfactual import CounterfactualService
    from backend.services.jury import aggregate_jury_votes

    fake_settings = Settings(
        _env_file=None,
        groq_api_key="gsk_test_dummy_key",
        openrouter_api_key="sk_or_test_dummy_key",
    )
    monkeypatch.setattr(main_module, "_sync_shared_settings", lambda: fake_settings)

    class _MockJury:
        async def deliberate(self, claim, active_exhibits, credibility, reinstated_ids=None):
            return aggregate_jury_votes(
                [
                    JurorVote(
                        juror_id=f"juror_{i}",
                        model_id="mock/model",
                        model_family="Mock",
                        verdict=VerdictLabel.REFUTED,
                        confidence=0.88,
                        decisive_exhibit_ids=[],
                        one_line_reasoning="Evidence refutes causal claim.",
                    )
                    for i in (1, 2, 3)
                ]
            )

    monkeypatch.setattr(
        main_module,
        "counterfactual_service",
        CounterfactualService(_MockJury(), main_module.trial_store),  # type: ignore[arg-type]
    )

    transport = httpx.ASGITransport(app=main_module.app)
    all_ok, check_results = await run_production_verification(
        backend_url="http://testserver",
        frontend_url="https://perjury-forgehacks.vercel.app",
        skip_live_trial=True,
        transport=transport,
        warmup_retries=1,
    )
    assert all_ok is True
    assert [r.status for r in check_results] == [
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "SKIP",
    ]
