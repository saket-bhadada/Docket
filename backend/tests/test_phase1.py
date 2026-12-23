"""Verification Gate 1 — PERJURY Phase 1.

Offline tests run by default. Live smoke tests require RUN_LIVE_TESTS=1 and
real keys in backend/.env:

    RUN_LIVE_TESTS=1 pytest backend/tests/test_phase1.py -v -s
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
import openai
import pytest
from pydantic import BaseModel, ValidationError

from backend.config import (
    LAWYER_PROMPT_CHARS_PER_SOURCE,
    MAX_SOURCE_TEXT_CHARS,
    ROLE_MODELS,
    ModelSpec,
    Settings,
)
from backend.models import (
    BailiffStatus,
    BailiffVerdict,
    ContextDiff,
    CredibilityLedger,
    Exhibit,
    ExhibitFragility,
    JuryConsensus,
    JurorVote,
    JuryRuling,
    RawExhibitSubmission,
    ReVoteRequest,
    ReVoteResponse,
    Side,
    SourceDocument,
    SourceSummary,
    SSEEvent,
    StressTestRequest,
    StressTestResponse,
    TrialMode,
    TrialRequest,
    TrialRound,
    VerdictLabel,
)
from backend.services.discovery import DiscoveryService, format_docket_for_lawyer, normalize_text
from backend.services.llm_client import (
    LLMAllFallbacksFailedError,
    LLMClient,
    extract_json_object,
)
from backend.main import app

LIVE = bool(os.getenv("RUN_LIVE_TESTS"))


def _offline_settings(**overrides: Any) -> Settings:
    base = dict(groq_api_key="test-groq", openrouter_api_key="test-or", tavily_api_key="test-tavily")
    base.update(overrides)
    return Settings(_env_file=None, **base)


class Ping(BaseModel):
    answer: str
    number: int


def _make_exhibit(exhibit_id: str = "EX-P1") -> Exhibit:
    return Exhibit(
        exhibit_id=exhibit_id,
        side=Side.prosecution,
        round=TrialRound.opening,
        argument="Coffee lowers mortality.",
        quote="coffee drinkers had a lower risk of death",
        source_id="SRC-1",
        source_url="https://example.com/a",
        source_title="Study",
        bailiff=BailiffVerdict(
            tier=BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
            fuzzy_match_score=97.5,
            credibility_penalty=-20,
            meter_delta=-4.0,
            verification_strength=0.3,
            rationale="Omitted the caveat sentence.",
            context_diff=ContextDiff(
                window_text="...coffee drinkers had a lower risk of death. This was not causal...",
                quote_start=3,
                quote_end=44,
                omitted_sentence="This was not causal.",
                omitted_start=46,
                omitted_end=66,
                contradiction_reason="Caveat negates causal reading.",
            ),
        ),
        is_admitted=False,
        is_struck=True,
    )


# ---------------------------------------------------------------------------
# Offline: models
# ---------------------------------------------------------------------------
def test_models_contract_and_sse_wire() -> None:
    # Enums
    assert {m.value for m in TrialMode} == {"claim", "chatbot_audit"}
    assert {s.value for s in Side} == {"prosecution", "defence"}
    assert {r.value for r in TrialRound} == {"opening", "cross_exam"}
    assert {b.value for b in BailiffStatus} == {
        "ADMITTED", "CONTESTED", "PERJURY_FABRICATED", "PERJURY_CONTEXT_AMPUTATION",
        "PERJURY_OVERREACH", "INADMISSIBLE_UNREACHABLE",
    }
    assert {v.value for v in VerdictLabel} == {"SUPPORTED", "REFUTED", "UNVERIFIABLE"}
    assert {c.value for c in JuryConsensus} == {"UNANIMOUS", "SPLIT", "HUNG_JURY"}

    # Request & discovery
    req = TrialRequest.model_validate({"mode": "claim", "input_text": "Coffee is healthy"})
    assert req.mode is TrialMode.claim and req.cached_case_id is None
    with pytest.raises(ValidationError):
        TrialRequest.model_validate({"mode": "nope", "input_text": "x"})
    with pytest.raises(ValidationError):
        TrialRequest.model_validate({"mode": "claim", "input_text": ""})

    doc = SourceDocument(source_id="SRC-1", url="https://x.org/a", title="T", domain="x.org", cleaned_text="abc")
    assert doc.fetch_status == "ok" and doc.origin == "web_search"
    # Backwards-compatibility: legacy "tavily_search" origin literal remains valid
    legacy_doc = SourceDocument(
        source_id="SRC-2", url="https://x.org/b", title="T2", domain="x.org", cleaned_text="abc", origin="tavily_search"
    )
    assert legacy_doc.origin == "tavily_search"
    summary = doc.to_summary()
    assert isinstance(summary, SourceSummary) and summary.char_count == 3
    with pytest.raises(ValidationError):
        SourceDocument(source_id="S", url="u", title="t", domain="d", cleaned_text="", fetch_status="broken")

    # Exhibits / bailiff / ledger
    RawExhibitSubmission(argument="a", quote="q", source_id="SRC-1")
    ex = _make_exhibit()
    assert Exhibit.model_validate_json(ex.model_dump_json()) == ex
    ledger = CredibilityLedger()
    assert (ledger.prosecution, ledger.defence, ledger.prosecution_strikes, ledger.defence_strikes) == (100, 100, 0, 0)

    # Jury
    votes = [
        JurorVote(juror_id=f"juror_{i}", model_id="m", model_family="f", verdict=VerdictLabel.SUPPORTED,
                  confidence=0.8, decisive_exhibit_ids=["EX-P1"], one_line_reasoning="ok")
        for i in (1, 2)
    ]
    dissent = JurorVote(juror_id="juror_3", model_id="m3", model_family="g", used_fallback=True,
                        verdict=VerdictLabel.REFUTED, confidence=0.6, decisive_exhibit_ids=[], one_line_reasoning="no")
    assert votes[0].used_fallback is False
    ruling = JuryRuling(consensus=JuryConsensus.SPLIT, final_verdict=VerdictLabel.SUPPORTED, avg_confidence=0.73,
                        final_meter_score=64.0, votes=[*votes, dissent], dissenting_vote=dissent)
    assert ruling.contradiction_summary is None

    # Counterfactuals
    rv = ReVoteRequest(trial_id="t1")
    assert rv.removed_exhibit_ids == [] and rv.reinstated_exhibit_ids == [] and rv.exhibits_fallback is None
    ReVoteRequest(trial_id="t1", removed_exhibit_ids=["EX-P1"], claim_fallback="c", exhibits_fallback=[ex],
                  credibility_fallback=ledger, original_verdict_fallback="SUPPORTED")
    ReVoteResponse(trial_id="t1", original_verdict=VerdictLabel.SUPPORTED, new_ruling=ruling,
                   verdict_flipped=False, meter_shift=-3.5, badges_awarded=["Objection Sustained"])
    st = StressTestRequest(trial_id="t1")
    assert st.max_exhibits_to_test == 4
    frag = ExhibitFragility(exhibit_id="EX-P1", action="removed", verdict_flipped=True,
                            new_verdict=VerdictLabel.UNVERIFIABLE, new_meter_score=50.0, badge="Keystone")
    StressTestResponse(trial_id="t1", classification="FRAGILE", keystone_exhibit_ids=["EX-P1"],
                       verdict_saving_objection_ids=[], results=[frag])

    # SSE envelope
    evt = SSEEvent(event="exhibit_admitted", trial_id="t1", data={"exhibit": ex.model_dump(mode="json")})
    wire = evt.to_sse_wire()
    assert wire.startswith("event: exhibit_admitted\n")
    assert wire.endswith("\n\n")
    data_line = wire.split("\n")[1]
    assert data_line.startswith("data: ")
    payload = json.loads(data_line[len("data: "):])
    assert payload["trial_id"] == "t1" and payload["event"] == "exhibit_admitted"
    assert payload["data"]["exhibit"]["bailiff"]["tier"] == "PERJURY_CONTEXT_AMPUTATION"
    with pytest.raises(ValidationError):
        SSEEvent(event="bad\nevent", trial_id="t1")


def test_role_models_roster() -> None:
    assert set(ROLE_MODELS) == {
        "lawyer",
        "prosecution_lawyer",
        "defence_lawyer",
        "bailiff",
        "juror_1",
        "juror_2",
        "juror_3",
        "baseline",
    }
    assert ROLE_MODELS["prosecution_lawyer"][0].model_id == "openai/gpt-oss-120b"
    assert ROLE_MODELS["defence_lawyer"][0].model_id == "qwen/qwen3.8-27b"
    assert LAWYER_PROMPT_CHARS_PER_SOURCE == 1300
    all_ids = {spec.model_id for chain in ROLE_MODELS.values() for spec in chain}
    assert "llama-3.1-8b-instant" not in all_ids and "llama-3.3-70b-versatile" not in all_ids
    assert ROLE_MODELS["juror_3"][0] == ModelSpec("openrouter", "google/gemma-4-26b-a4b-it:free", "Google Gemma", False)


# ---------------------------------------------------------------------------
# Offline: LLM client
# ---------------------------------------------------------------------------
def _rate_limit_error() -> openai.RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(429, request=request, json={"error": {"message": "rate limited"}})
    return openai.RateLimitError("Rate limit reached", response=response, body=None)


async def test_llm_fallback_on_429(monkeypatch: pytest.MonkeyPatch) -> None:
    client = LLMClient(settings=_offline_settings())
    calls: list[str] = []

    async def fake_invoke(spec: ModelSpec, messages: list[dict[str, str]], **_: Any) -> str:
        calls.append(spec.model_id)
        if len(calls) == 1:
            raise _rate_limit_error()
        assert "JSON Schema" in messages[0]["content"]
        return '{"answer": "pong", "number": 7}'

    monkeypatch.setattr(client, "_invoke_provider", fake_invoke)
    async with client:
        result = await client.call_json("juror_1", "You are a test.", "Say pong.", Ping)

    assert calls == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert result.parsed == Ping(answer="pong", number=7)
    assert result.used_fallback is True
    assert result.model_id == "openai/gpt-oss-20b"
    assert result.provider == "groq" and result.model_family == "OpenAI GPT-OSS"
    assert result.latency_ms >= 0


async def test_llm_json_fence_stripping_and_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pure helper: fences, chatter, and <think> blocks.
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Sure! Here you go:\n{"a": {"b": 2}}\nHope that helps.') == {"a": {"b": 2}}
    assert extract_json_object('<think>maybe {x}</think>{"a": 3}') == {"a": 3}

    client = LLMClient(settings=_offline_settings())

    # Case 1: fenced response parses on first try, no repair needed.
    fenced_calls: list[int] = []

    async def fenced(spec: ModelSpec, messages: list[dict[str, str]], **_: Any) -> str:
        fenced_calls.append(len(messages))
        return 'Here is the JSON:\n```json\n{"answer": "fenced", "number": 1}\n```'

    monkeypatch.setattr(client, "_invoke_provider", fenced)
    r1 = await client.call_json("juror_2", "sys", "user", Ping)
    assert r1.parsed.answer == "fenced" and r1.used_fallback is False
    assert fenced_calls == [2]
    assert r1.model_id == "qwen/qwen3.8-27b"

    # Case 2: invalid JSON first, corrected on the single repair pass (same model).
    repair_calls: list[tuple[str, list[dict[str, str]], float]] = []

    async def broken_then_fixed(spec: ModelSpec, messages: list[dict[str, str]], temperature: float, **_: Any) -> str:
        repair_calls.append((spec.model_id, messages, temperature))
        if len(repair_calls) == 1:
            return '{"answer": "oops", "number": "not-a-number"'  # truncated + wrong type
        return '{"answer": "repaired", "number": 42}'

    monkeypatch.setattr(client, "_invoke_provider", broken_then_fixed)
    r2 = await client.call_json("juror_2", "sys", "user", Ping)
    assert r2.parsed == Ping(answer="repaired", number=42)
    assert r2.used_fallback is False
    assert len(repair_calls) == 2
    assert repair_calls[0][0] == repair_calls[1][0] == "qwen/qwen3.8-27b"
    repair_msgs = repair_calls[1][1]
    assert repair_msgs[-2]["role"] == "assistant" and repair_msgs[-1]["role"] == "user"
    assert "corrected JSON" in repair_msgs[-1]["content"]
    assert repair_calls[1][2] == 0.0

    # Case 3: persistent garbage advances through the chain, then raises with reasons.
    async def always_garbage(spec: ModelSpec, messages: list[dict[str, str]], **_: Any) -> str:
        return "I refuse to output JSON."

    monkeypatch.setattr(client, "_invoke_provider", always_garbage)
    with pytest.raises(LLMAllFallbacksFailedError) as exc_info:
        await client.call_json("juror_1", "sys", "user", Ping)
    assert [f.reason for f in exc_info.value.failures] == ["validation_failed_after_repair"] * 2
    await client.aclose()


async def test_llm_skips_provider_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = LLMClient(settings=_offline_settings(openrouter_api_key=""))
    seen: list[str] = []

    async def fake(spec: ModelSpec, messages: list[dict[str, str]], **_: Any) -> str:
        seen.append(spec.model_id)
        return '{"answer": "groq", "number": 3}'

    monkeypatch.setattr(client, "_invoke_provider", fake)
    result = await client.call_json("juror_3", "sys", "user", Ping)
    assert seen == ["openai/gpt-oss-20b"]
    assert result.provider == "groq" and result.used_fallback is True
    await client.aclose()


# ---------------------------------------------------------------------------
# Offline: discovery
# ---------------------------------------------------------------------------
_GOOD_HTML = """<!doctype html><html><head><title>Coffee and Longevity Study</title></head>
<body><nav>Home | About</nav><article><h1>Coffee and Longevity</h1>
{paras}
</article><footer>Copyright 2026</footer></body></html>""".format(
    paras="\n".join(
        f"<p>Paragraph {i}: In a prospective cohort of 500,000 adults followed for ten years, "
        "participants who drank two to four cups of coffee per day had a modestly lower risk of "
        "all-cause mortality. However, the authors cautioned that the association was observational "
        "and could not establish causation, since confounding by lifestyle factors remained possible.</p>"
        for i in range(1, 7)
    )
)
_RAW_CONTENT = ("A meta-analysis of 40 studies found coffee intake was inversely associated with mortality. " * 12).strip()


def _discovery_handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "en.wikipedia.org" and request.url.path == "/w/api.php":
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [
                        {"title": "Health effects of coffee", "snippet": "<span>Coffee</span> consumption and mortality."},
                        {"title": "Caffeine", "snippet": "Central nervous system stimulant."},
                    ]
                }
            },
        )
    if host == "en.wikipedia.org":
        return httpx.Response(200, html=_GOOD_HTML)
    if host == "r.jina.ai":
        if "jina-rescued.example.com" in str(request.url):
            return httpx.Response(200, text=f"Title: Jina Rescued Meta-Analysis\n\nMarkdown Content:\n{_RAW_CONTENT}")
        return httpx.Response(403, text="Forbidden")
    if host == "blocked.example.com":
        return httpx.Response(403, text="Forbidden")
    if host == "slow.example.com":
        raise httpx.ReadTimeout("read timed out", request=request)
    if host in {"good.example.com", "cited.example.org"}:
        return httpx.Response(200, html=_GOOD_HTML)
    if host == "jina-rescued.example.com":
        return httpx.Response(200, html="<html><body><div id='app'></div></body></html>")
    return httpx.Response(404)


async def test_discovery_handles_paywall_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    service = DiscoveryService(settings=_offline_settings(), transport=httpx.MockTransport(_discovery_handler))

    def _fake_ddgs_sync(q: str, max_results: int, backend: str = "auto") -> list[dict[str, str]]:
        hits = [
            {"href": "https://www.youtube.com/watch?v=coffee123", "title": "Video", "body": "filtered out"},
            {"href": "https://x.com/post/999", "title": "Tweet", "body": "filtered out"},
            {"href": "https://blocked.example.com/article", "title": "Paywalled Journal", "body": "DDGS snippet must NOT override 403 paywall"},
            {"href": "https://slow.example.com/post", "title": "Slow Blog", "body": "DDGS snippet must NOT override timeout"},
            {"href": "https://good.example.com/study", "title": "", "body": "Observational cohort snippet."},
            {"href": "https://jina-rescued.example.com/meta#section", "title": "Meta-analysis", "body": "Meta-analysis snippet."},
        ]
        return hits[::-1] if "fact check" in q else hits

    monkeypatch.setattr(service, "_ddgs_text_sync", _fake_ddgs_sync)
    async with service:
        docket = await service.build_docket(
            "Drinking 4 cups of coffee a day reduces all-cause mortality",
            extra_urls=["https://cited.example.org/claim"],
            max_sources=6,
        )

    assert list(docket) == [f"SRC-{i}" for i in range(1, len(docket) + 1)]
    by_domain = {d.domain: d for d in docket.values()}
    assert "youtube.com" not in by_domain and "x.com" not in by_domain
    assert len(docket) == 5  # 1 citation + 4 unique non-video search hits (deduped)

    cited = docket["SRC-1"]
    assert cited.origin == "chatbot_citation" and cited.domain == "cited.example.org"
    assert cited.fetch_status == "ok"

    paywalled = by_domain["blocked.example.com"]
    assert paywalled.fetch_status == "paywalled" and paywalled.cleaned_text == ""

    slow = by_domain["slow.example.com"]
    assert slow.fetch_status == "timeout" and slow.cleaned_text == ""

    good = by_domain["good.example.com"]
    assert good.fetch_status == "ok" and good.origin == "web_search"
    assert "could not establish causation" in good.cleaned_text
    assert "Home | About" not in good.cleaned_text
    assert good.title == "Coffee and Longevity Study"
    assert "  " not in good.cleaned_text

    rescued = by_domain["jina-rescued.example.com"]
    assert rescued.fetch_status == "ok" and rescued.cleaned_text.startswith("A meta-analysis")

    for doc in docket.values():
        assert len(doc.cleaned_text) <= MAX_SOURCE_TEXT_CHARS
        assert doc.to_summary().char_count == len(doc.cleaned_text)

    lawyer_text = format_docket_for_lawyer(docket)
    assert "[SRC-1] " in lawyer_text and "(good.example.com)" in lawyer_text
    assert "blocked.example.com" not in lawyer_text and "slow.example.com" not in lawyer_text
    for block in lawyer_text.split("\n\n---\n\n"):
        body = block.split("\n", 2)[2]
        assert len(body) <= LAWYER_PROMPT_CHARS_PER_SOURCE + len("\n[…excerpt truncated…]")


async def test_discovery_wikipedia_fallback_when_ddgs_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    service = DiscoveryService(settings=_offline_settings(), transport=httpx.MockTransport(_discovery_handler))
    monkeypatch.setattr(service, "_ddgs_text_sync", lambda q, max_results, backend="auto": [])
    async with service:
        docket = await service.build_docket("Coffee consumption mortality", max_sources=4)
    assert len(docket) == 2
    assert all(d.domain == "en.wikipedia.org" and d.fetch_status == "ok" and d.origin == "web_search" for d in docket.values())


def test_normalize_text_preserves_punctuation_and_truncates() -> None:
    raw = "Hello,   world!\r\n\r\n\n  This is [a link](https://x.com).\t Done?  \n" + "x" * 30000
    out = normalize_text(raw)
    assert out.startswith("Hello, world!\nThis is a link. Done?\n")
    assert len(out) == MAX_SOURCE_TEXT_CHARS


async def test_fastapi_postman_harness_endpoints() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        health = await ac.get("/api/health")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["status"] == "ok" and set(hdata["role_models"]) == set(ROLE_MODELS)

        disc = await ac.post("/api/phase1/discovery", json={"simulate_mock": True})
        assert disc.status_code == 200
        ddata = disc.json()
        assert ddata["mode"] == "mock_offline"
        assert ddata["status_counts"] == {"ok": 2, "paywalled": 1, "timeout": 1}

        llm = await ac.post(
            "/api/phase1/llm",
            json={
                "role": "juror_1",
                "simulate_mock": True,
                "simulate_primary_429": True,
                "simulate_repair_pass": True,
            },
        )
        assert llm.status_code == 200
        ldata = llm.json()
        assert ldata["used_fallback"] is True
        assert ldata["model_id"] == "openai/gpt-oss-20b"
        assert ldata["provider_invocations"] == 3

        valid = await ac.post(
            "/api/phase1/contracts/validate",
            json={"mode": "claim", "input_text": "Coffee lowers mortality"},
        )
        assert valid.status_code == 200 and valid.json()["valid"] is True

        invalid = await ac.post(
            "/api/phase1/contracts/validate",
            json={"mode": "bad_mode", "input_text": ""},
        )
        assert invalid.status_code == 422

        sse = await ac.get("/api/phase1/sse-stream?trial_id=t-sse&delay_ms=0")
        assert sse.status_code == 200
        assert sse.headers["content-type"].startswith("text/event-stream")
        assert "event: docket_ready\n" in sse.text and "event: jury_ruling\n" in sse.text


# ---------------------------------------------------------------------------
# Live smoke tests
# ---------------------------------------------------------------------------
@pytest.mark.live
@pytest.mark.skipif(not LIVE, reason="set RUN_LIVE_TESTS=1 to run live API smoke tests")
async def test_live_llm_jurors() -> None:
    async with LLMClient() as client:
        for role in ("juror_1", "juror_2", "juror_3"):
            result = await client.call_json(
                role,
                "You are a terse test harness.",
                'Return a JSON object with answer set to "pong" and number set to 7.',
                Ping,
                max_tokens=400,
            )
            print(f"\n[{role}] provider={result.provider} model={result.model_id} "
                  f"fallback={result.used_fallback} latency={result.latency_ms}ms parsed={result.parsed}")
            assert result.parsed.number == 7


@pytest.mark.live
@pytest.mark.skipif(not LIVE, reason="set RUN_LIVE_TESTS=1 to run live API smoke tests")
async def test_live_discovery_docket() -> None:
    started = time.perf_counter()
    async with DiscoveryService() as service:
        docket = await service.build_docket("Drinking 4 cups of coffee a day reduces all-cause mortality")
    elapsed = time.perf_counter() - started
    print(f"\nDocket built in {elapsed:.2f}s")
    for doc in docket.values():
        print(f"  {doc.source_id} [{doc.fetch_status}] {len(doc.cleaned_text):>6} chars  {doc.domain}  {doc.title[:60]}")
    ok = [d for d in docket.values() if d.fetch_status == "ok" and len(d.cleaned_text) > 500]
    assert len(ok) >= 3
