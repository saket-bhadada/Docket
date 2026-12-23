"""PERJURY FastAPI server — Phase 4 Chatbot Audit, Instant Case Cache & Stratified Benchmark.

Primary routes:
- ``GET  /health``                        Health status (phase: 4, active_trials, cached_cases)
- ``GET  /api/cases``                     Pre-cached Instant Case File metadata list
- ``GET  /api/benchmark``                 50-claim stratified benchmark metrics (ready or pending)
- ``POST /api/trial/stream``              Live courtroom SSE stream or zero-latency cached replay
- ``GET  /api/trial/{trial_id}``          Stored trial record (LRU + TTL in-memory store)
- ``POST /api/trial/re-vote``             "Collapse the Case" counterfactual re-vote
- ``POST /api/trial/stress-test``         Fragility stress test (keystone / verdict-saving objections)

Phase 1 diagnostic / Postman routes (preserved for isolated testing):
- ``GET  /api/health``
- ``POST /api/phase1/discovery``
- ``POST /api/phase1/llm``
- ``POST /api/phase1/contracts/validate``
- ``GET  /api/phase1/sse-stream``
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

# Ensure `backend.*` absolute imports resolve cleanly both when running from repo root
# (`pytest`) and when Render runs `uvicorn main:app` inside `rootDir: backend`.
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import httpx
import openai
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.config import (
    BACKEND_DIR,
    CONTEXT_WINDOW_RADIUS,
    CREDIBILITY_PENALTIES,
    ENV_FILE,
    FETCH_TIMEOUT_SECONDS,
    FUZZY_MATCH_THRESHOLD,
    LAWYER_PROMPT_CHARS_PER_SOURCE,
    LLM_TIMEOUT_SECONDS,
    MAX_DISCOVERY_SOURCES,
    MAX_SOURCE_TEXT_CHARS,
    ROLE_MODELS,
    ROOT_ENV_FILE,
    ModelSpec,
    Settings,
    get_settings,
)
from backend.models import (
    BailiffStatus,
    BailiffVerdict,
    ContextDiff,
    CredibilityLedger,
    Exhibit,
    JuryConsensus,
    JurorVote,
    JuryRuling,
    ReVoteRequest,
    ReVoteResponse,
    Side,
    SourceDocument,
    SourceSummary,
    SSEEvent,
    StressTestRequest,
    StressTestResponse,
    TrialRequest,
    TrialRound,
    VerdictLabel,
)
from backend.services.bailiff import BailiffService
from backend.services.case_cache import CaseCacheService
from backend.services.counterfactual import CounterfactualService, TrialNotFoundError
from backend.services.discovery import DiscoveryService, format_docket_for_lawyer
from backend.services.jury import JuryService
from backend.services.lawyers import LawyerService
from backend.services.llm_client import LLMAllFallbacksFailedError, LLMClient
from backend.services.trial_runner import TrialRunner
from backend.store.memory import StoredTrial, TrialStore

RoleName = Literal[
    "lawyer",
    "prosecution_lawyer",
    "defence_lawyer",
    "bailiff",
    "juror_1",
    "juror_2",
    "juror_3",
    "baseline",
]

SSE_STREAM_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _env_mtimes() -> tuple[float | None, float | None]:
    return (
        ENV_FILE.stat().st_mtime if ENV_FILE.exists() else None,
        ROOT_ENV_FILE.stat().st_mtime if ROOT_ENV_FILE.exists() else None,
    )


_last_env_mtimes: tuple[float | None, float | None] = _env_mtimes()


def _fresh_settings() -> Settings:
    """Reload settings from backend/.env, root .env, and env vars."""
    return Settings()


def _sync_shared_settings() -> Settings:
    """Refresh singleton settings if backend/.env or root .env changed on disk."""
    global _last_env_mtimes
    current = _env_mtimes()
    if current != _last_env_mtimes:
        _last_env_mtimes = current
        updated = Settings()
        llm_client._settings = updated
        llm_client._clients.clear()
        discovery_service._settings = updated
    return llm_client._settings


def build_trial_runner() -> TrialRunner:
    """Factory used by POST /api/trial/stream (cleanly monkeypatchable in tests).

    Uses shared singletons; TrialRunner does not close services it did not create.
    """
    _sync_shared_settings()
    return TrialRunner(
        discovery=discovery_service,
        lawyers=lawyer_service,
        bailiff=bailiff_service,
        jury_service=jury_service,
        trial_store=trial_store,
        case_cache=case_cache_service,
    )


# ---------------------------------------------------------------------------
# Data paths & shared singletons (network clients are created lazily on first use).
# NOTE: API keys are read once at startup; restart uvicorn after editing backend/.env.
# ---------------------------------------------------------------------------
CACHED_CASES_DIR = BACKEND_DIR / "data" / "cached_cases"
BENCHMARK_CLAIMS_PATH = BACKEND_DIR / "data" / "benchmark" / "claims_50.json"
BENCHMARK_RESULTS_PATH = BACKEND_DIR / "data" / "benchmark" / "results_latest.json"

_boot_settings = get_settings()
llm_client = LLMClient(settings=_boot_settings)
discovery_service = DiscoveryService(settings=_boot_settings)
lawyer_service = LawyerService(llm_client=llm_client)
bailiff_service = BailiffService(llm_client=llm_client)
trial_store = TrialStore()
jury_service = JuryService(llm_client=llm_client)
counterfactual_service = CounterfactualService(jury_service, trial_store)
case_cache_service = CaseCacheService(CACHED_CASES_DIR)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await discovery_service.aclose()
    await llm_client.aclose()


app = FastAPI(
    title="PERJURY API",
    version="0.4.0",
    description=(
        "Adversarial courtroom fact-checking backend (Phase 4: Discovery Docket, "
        "Chatbot Audit Mode, Prosecution & Defence Lawyers, 4-Tier Live Perjury Bailiff, "
        "Blind 3-Model Jury, Counterfactual Engine, Instant Case Cache, and 50-Claim Benchmark)."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_boot_settings.allowed_origins_list,
    allow_origin_regex=_boot_settings.effective_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["X-Accel-Buffering"],
)


# ---------------------------------------------------------------------------
# Core Endpoints
# ---------------------------------------------------------------------------
@app.get("/", tags=["Overview"])
async def root() -> dict[str, Any]:
    return {
        "service": "perjury-backend",
        "phase": 4,
        "docs_url": "/docs",
        "endpoints": {
            "health": "GET /health",
            "cases": "GET /api/cases",
            "benchmark": "GET /api/benchmark",
            "trial_stream": "POST /api/trial/stream",
            "trial_record": "GET /api/trial/{trial_id}",
            "re_vote": "POST /api/trial/re-vote",
            "stress_test": "POST /api/trial/stress-test",
            "detailed_health": "GET /api/health",
        },
    }


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, Any]:
    settings = _sync_shared_settings()
    return {
        "status": "ok",
        "service": "perjury-backend",
        "phase": 4,
        "active_trials": trial_store.count(),
        "cached_cases": len(case_cache_service.list_cases()),
        "keys_configured": {
            "groq": bool(settings.groq_api_key),
            "openrouter": bool(settings.openrouter_api_key),
        },
    }


@app.head("/health", tags=["Health"], include_in_schema=False)
async def health_head() -> Response:
    return Response(status_code=200)


@app.get("/ping", tags=["Health"])
async def ping() -> dict[str, Any]:
    """Ultra-lightweight keep-alive ping for Render / uptime monitors."""
    return {"status": "ok", "ts": int(time.time())}


@app.head("/ping", tags=["Health"], include_in_schema=False)
async def ping_head() -> Response:
    return Response(status_code=200)


@app.get("/api/cases", tags=["Cases"])
async def list_cached_cases() -> dict[str, Any]:
    return {"cases": [c.model_dump(mode="json") for c in case_cache_service.list_cases()]}


@app.get("/api/benchmark", tags=["Benchmark"])
async def get_benchmark() -> dict[str, Any]:
    if BENCHMARK_RESULTS_PATH.exists():
        payload = json.loads(BENCHMARK_RESULTS_PATH.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return {"status": "ready", **payload}

    claims: list[dict[str, Any]] = []
    if BENCHMARK_CLAIMS_PATH.exists():
        raw_claims = json.loads(BENCHMARK_CLAIMS_PATH.read_text(encoding="utf-8"))
        if isinstance(raw_claims, list):
            claims = [c for c in raw_claims if isinstance(c, dict)]

    stratum_counts = dict(Counter(str(c.get("stratum", "unknown")) for c in claims))
    return {
        "status": "pending",
        "claims_count": len(claims),
        "stratum_counts": stratum_counts,
        "message": (
            "Benchmark evaluation has not been run yet. Execute "
            "`python backend/scripts/run_benchmark.py` to generate results_latest.json."
        ),
    }


@app.post("/api/trial/stream", tags=["Trial"])
async def stream_trial(request: TrialRequest) -> StreamingResponse:
    if request.cached_case_id is not None:
        if not case_cache_service.has_case(request.cached_case_id):
            raise HTTPException(
                status_code=404,
                detail=f"Cached case {request.cached_case_id!r} not found.",
            )
        cached_id = request.cached_case_id

        async def cached_event_generator() -> AsyncIterator[str]:
            async for event in case_cache_service.replay_stream(
                cached_id,
                trial_store,
                delay_s=case_cache_service.replay_delay_s,
            ):
                yield event.to_sse_wire()

        return StreamingResponse(
            cached_event_generator(),
            media_type="text/event-stream",
            headers=dict(SSE_STREAM_HEADERS),
        )

    runner = build_trial_runner()

    async def event_generator() -> AsyncIterator[str]:
        async for event in runner.run_trial_stream(request):
            yield event.to_sse_wire()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers=dict(SSE_STREAM_HEADERS),
    )


@app.post("/api/trial/re-vote", response_model=ReVoteResponse, tags=["Counterfactuals"])
async def re_vote(request: ReVoteRequest) -> ReVoteResponse:
    _sync_shared_settings()
    try:
        return await counterfactual_service.run_re_vote(request)
    except TrialNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/trial/stress-test", response_model=StressTestResponse, tags=["Counterfactuals"])
async def stress_test(request: StressTestRequest) -> StressTestResponse:
    _sync_shared_settings()
    try:
        return await counterfactual_service.run_stress_test(request)
    except TrialNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/trial/{trial_id}", response_model=StoredTrial, tags=["Trial"])
async def get_trial(trial_id: str) -> StoredTrial:
    trial = trial_store.get(trial_id)
    if trial is None:
        raise HTTPException(status_code=404, detail=f"Trial {trial_id!r} not found or expired.")
    return trial


# ---------------------------------------------------------------------------
# Phase 1 Diagnostic & Postman Probe Endpoints
# ---------------------------------------------------------------------------
class DiscoveryProbeRequest(BaseModel):
    query: str = Field(
        default="Drinking 4 cups of coffee a day reduces all-cause mortality",
        description="Claim or topic to search keylessly via DDGS + Wikipedia fallback.",
    )
    extra_urls: list[str] = Field(default_factory=list)
    max_sources: int = Field(default=MAX_DISCOVERY_SOURCES, ge=1, le=12)
    simulate_mock: bool = Field(default=False)


class DiscoveryProbeResponse(BaseModel):
    mode: Literal["mock_offline", "live_web_discovery"]
    elapsed_ms: int
    total_sources: int
    status_counts: dict[str, int]
    summaries: list[SourceSummary]
    lawyer_prompt_preview: str
    docket: dict[str, SourceDocument]


class LLMProbeOutput(BaseModel):
    verdict_hint: VerdictLabel
    confidence: float = Field(ge=0.0, le=1.0)
    one_line_summary: str
    key_points: list[str] = Field(default_factory=list)


class LLMProbeRequest(BaseModel):
    role: RoleName = "juror_1"
    system_prompt: str = "You are an impartial fact-checking probe. Assess the user's claim concisely."
    user_prompt: str = (
        "Claim: Pure water boils at 100 degrees Celsius at standard sea-level atmospheric pressure (1 atm)."
    )
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    max_tokens: int = Field(default=500, ge=64, le=4000)
    simulate_mock: bool = Field(default=False)
    simulate_primary_429: bool = Field(default=False)
    simulate_repair_pass: bool = Field(default=False)


class LLMProbeResponse(BaseModel):
    mode: Literal["mock_offline", "live_api"]
    role: RoleName
    provider: str
    model_id: str
    model_family: str
    used_fallback: bool
    provider_invocations: int
    latency_ms: int
    parsed: LLMProbeOutput


_MOCK_ARTICLE_HTML = (
    "<!doctype html><html><head><title>Prospective Cohort Study on Coffee & Mortality</title></head>"
    "<body><article><h1>Coffee Intake and All-Cause Mortality</h1>"
    + "".join(
        f"<p>Section {i}: Across 498,134 participants followed over 10 years, drinking 2 to 4 cups of "
        "coffee daily was associated with a 12% lower hazard of all-cause mortality. However, the authors "
        "emphasized that observational designs cannot prove causality and residual confounding by diet or "
        "socioeconomic status could not be excluded.</p>"
        for i in range(1, 6)
    )
    + "</article></body></html>"
)
_MOCK_RAW_CONTENT = (
    "Umbrella review of 201 meta-analyses: moderate coffee consumption (3-4 cups/day) showed lower "
    "relative risk of all-cause mortality compared with non-drinkers, though randomized trial evidence "
    "for long-term mortality endpoints remains unavailable. "
) * 5


def _mock_discovery_handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "r.jina.ai":
        return httpx.Response(403, text="Forbidden")
    if host == "paywalled-journal.example.com":
        return httpx.Response(403, text="Subscribers only")
    if host == "slow-server.example.net":
        raise httpx.ReadTimeout("Simulated upstream read timeout", request=request)
    if host == "review.example.org":
        return httpx.Response(
            200,
            html=f"<!doctype html><html><head><title>BMJ Umbrella Review</title></head><body><article><p>{_MOCK_RAW_CONTENT}</p></article></body></html>",
        )
    return httpx.Response(200, html=_MOCK_ARTICLE_HTML)


@app.get("/api/health", tags=["Health"])
async def detailed_health() -> dict[str, Any]:
    settings = _fresh_settings()
    keys = {
        "groq": bool(settings.groq_api_key),
        "openrouter": bool(settings.openrouter_api_key),
    }
    roster: dict[str, list[dict[str, Any]]] = {}
    for role, chain in ROLE_MODELS.items():
        roster[role] = [
            {
                "priority": idx + 1,
                "provider": spec.provider,
                "model_id": spec.model_id,
                "model_family": spec.model_family,
                "supports_reasoning_effort": spec.supports_reasoning_effort,
                "provider_key_ready": keys[spec.provider],
            }
            for idx, spec in enumerate(chain)
        ]
    return {
        "status": "ok",
        "service": "perjury-backend",
        "phase": 4,
        "cached_cases": len(case_cache_service.list_cases()),
        "env_file": str(ENV_FILE),
        "env_file_exists": ENV_FILE.exists(),
        "api_keys_configured": keys,
        "allowed_origins": settings.allowed_origins_list,
        "constants": {
            "LLM_TIMEOUT_SECONDS": LLM_TIMEOUT_SECONDS,
            "FETCH_TIMEOUT_SECONDS": FETCH_TIMEOUT_SECONDS,
            "MAX_DISCOVERY_SOURCES": MAX_DISCOVERY_SOURCES,
            "MAX_SOURCE_TEXT_CHARS": MAX_SOURCE_TEXT_CHARS,
            "LAWYER_PROMPT_CHARS_PER_SOURCE": LAWYER_PROMPT_CHARS_PER_SOURCE,
            "FUZZY_MATCH_THRESHOLD": FUZZY_MATCH_THRESHOLD,
            "CONTEXT_WINDOW_RADIUS": CONTEXT_WINDOW_RADIUS,
            "CREDIBILITY_PENALTIES": CREDIBILITY_PENALTIES,
        },
        "role_models": roster,
    }


@app.post("/api/phase1/discovery", response_model=DiscoveryProbeResponse, tags=["Phase 1 Probes"])
async def probe_discovery(body: DiscoveryProbeRequest) -> DiscoveryProbeResponse:
    started = time.perf_counter()

    if body.simulate_mock:
        mock_settings = Settings(_env_file=None)
        transport = httpx.MockTransport(_mock_discovery_handler)
        mode: Literal["mock_offline", "live_web_discovery"] = "mock_offline"
        async with DiscoveryService(settings=mock_settings, transport=transport) as svc:
            async def _mock_search_urls(query: str, max_results: int) -> list[dict[str, str]]:
                return [
                    {"url": "https://cohort.example.org/coffee-study", "title": "", "body": ""},
                    {
                        "url": "https://review.example.org/umbrella-meta",
                        "title": "BMJ Umbrella Review of Coffee Meta-Analyses",
                        "body": _MOCK_RAW_CONTENT[:220],
                    },
                    {
                        "url": "https://paywalled-journal.example.com/fulltext",
                        "title": "Paywalled Editorial on Caffeine",
                        "body": "Subscribers only snippet",
                    },
                    {
                        "url": "https://slow-server.example.net/report",
                        "title": "Unresponsive Archive Mirror",
                        "body": "Mirror snippet",
                    },
                ]

            svc._search_urls = _mock_search_urls  # type: ignore[method-assign]
            docket = await svc.build_docket(
                query=body.query,
                extra_urls=body.extra_urls,
                max_sources=body.max_sources,
            )
    else:
        settings = _fresh_settings()
        mode = "live_web_discovery"
        async with DiscoveryService(settings=settings) as svc:
            docket = await svc.build_docket(
                query=body.query,
                extra_urls=body.extra_urls,
                max_sources=body.max_sources,
            )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    counts = dict(Counter(doc.fetch_status for doc in docket.values()))
    summaries = [doc.to_summary() for doc in docket.values()]
    return DiscoveryProbeResponse(
        mode=mode,
        elapsed_ms=elapsed_ms,
        total_sources=len(docket),
        status_counts=counts,
        summaries=summaries,
        lawyer_prompt_preview=format_docket_for_lawyer(docket),
        docket=docket,
    )


@app.post("/api/phase1/llm", response_model=LLMProbeResponse, tags=["Phase 1 Probes"])
async def probe_llm(body: LLMProbeRequest) -> Any:
    invocations = 0

    if body.simulate_mock:
        mock_settings = Settings(
            _env_file=None,
            groq_api_key="mock-groq-key",
            openrouter_api_key="mock-openrouter-key",
        )
        client = LLMClient(settings=mock_settings)

        async def _mock_invoke(
            spec: ModelSpec,
            messages: list[dict[str, str]],
            temperature: float,
            max_tokens: int,
            timeout_s: float,
        ) -> str:
            nonlocal invocations
            invocations += 1
            if body.simulate_primary_429 and invocations == 1:
                req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
                resp = httpx.Response(429, request=req, json={"error": {"message": "Simulated 429"}})
                raise openai.RateLimitError("Simulated 429 rate limit on primary model", response=resp, body=None)

            valid_payload = json.dumps(
                {
                    "verdict_hint": "SUPPORTED",
                    "confidence": 0.94,
                    "one_line_summary": f"Mock structured JSON response generated via {spec.model_id}.",
                    "key_points": [
                        f"Role tested: {body.role}",
                        f"Provider: {spec.provider} ({spec.model_family})",
                        "Validated strictly against LLMProbeOutput Pydantic v2 schema.",
                    ],
                }
            )
            first_call_on_active_model = invocations == (2 if body.simulate_primary_429 else 1)
            if body.simulate_repair_pass and first_call_on_active_model:
                return '```json\n{"verdict_hint": "SUPPORTED", "confidence": "not-a-float"\n```'
            return f"```json\n{valid_payload}\n```"

        client._invoke_provider = _mock_invoke  # type: ignore[method-assign]
        async with client:
            result = await client.call_json(
                role=body.role,
                system_prompt=body.system_prompt,
                user_prompt=body.user_prompt,
                schema=LLMProbeOutput,
                temperature=body.temperature,
                max_tokens=body.max_tokens,
            )
        return LLMProbeResponse(
            mode="mock_offline",
            role=body.role,
            provider=result.provider,
            model_id=result.model_id,
            model_family=result.model_family,
            used_fallback=result.used_fallback,
            provider_invocations=invocations,
            latency_ms=result.latency_ms,
            parsed=result.parsed,
        )

    settings = _fresh_settings()
    async with LLMClient(settings=settings) as client:
        orig_invoke = client._invoke_provider

        async def _counted_invoke(*args: Any, **kwargs: Any) -> str:
            nonlocal invocations
            invocations += 1
            return await orig_invoke(*args, **kwargs)

        client._invoke_provider = _counted_invoke  # type: ignore[method-assign]
        try:
            result = await client.call_json(
                role=body.role,
                system_prompt=body.system_prompt,
                user_prompt=body.user_prompt,
                schema=LLMProbeOutput,
                temperature=body.temperature,
                max_tokens=body.max_tokens,
            )
        except LLMAllFallbacksFailedError as exc:
            return JSONResponse(
                status_code=503,
                content={
                    "error": f"All models in fallback chain failed for role '{body.role}'.",
                    "tip": (
                        "Add GROQ_API_KEY and/or OPENROUTER_API_KEY to backend/.env for live calls, "
                        "or pass 'simulate_mock': true in the request body to test fallback/repair offline."
                    ),
                    "failures": [
                        {
                            "provider": f.provider,
                            "model_id": f.model_id,
                            "reason": f.reason,
                            "detail": f.detail,
                        }
                        for f in exc.failures
                    ],
                },
            )

    return LLMProbeResponse(
        mode="live_api",
        role=body.role,
        provider=result.provider,
        model_id=result.model_id,
        model_family=result.model_family,
        used_fallback=result.used_fallback,
        provider_invocations=invocations,
        latency_ms=result.latency_ms,
        parsed=result.parsed,
    )


@app.post("/api/phase1/contracts/validate", tags=["Phase 1 Probes"])
async def validate_trial_request(request: TrialRequest) -> dict[str, Any]:
    return {
        "valid": True,
        "normalized_request": request.model_dump(mode="json"),
        "initial_credibility_ledger": CredibilityLedger().model_dump(mode="json"),
    }


@app.get("/api/phase1/sse-stream", tags=["Phase 1 Probes"])
async def sse_stream_demo(
    trial_id: str = Query(default="trial-demo-001"),
    delay_ms: int = Query(default=300, ge=0, le=2000),
) -> StreamingResponse:
    admitted_exhibit = Exhibit(
        exhibit_id="EX-P1",
        side=Side.prosecution,
        round=TrialRound.opening,
        argument="Large cohort data shows moderate coffee drinkers had lower all-cause mortality.",
        quote="drinking 2 to 4 cups of coffee daily was associated with a 12% lower hazard of all-cause mortality",
        source_id="SRC-1",
        source_url="https://cohort.example.org/coffee-study",
        source_title="Prospective Cohort Study on Coffee & Mortality",
        bailiff=BailiffVerdict(
            tier=BailiffStatus.ADMITTED,
            fuzzy_match_score=99.2,
            credibility_penalty=0,
            meter_delta=8.5,
            verification_strength=0.95,
            rationale="Exact verbatim quote verified in SRC-1 without surrounding contradiction.",
        ),
        is_admitted=True,
        is_struck=False,
    )
    struck_exhibit = Exhibit(
        exhibit_id="EX-P2",
        side=Side.prosecution,
        round=TrialRound.cross_exam,
        argument="The cohort study proves coffee causally prevents death.",
        quote="associated with a 12% lower hazard of all-cause mortality",
        source_id="SRC-1",
        source_url="https://cohort.example.org/coffee-study",
        source_title="Prospective Cohort Study on Coffee & Mortality",
        bailiff=BailiffVerdict(
            tier=BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
            fuzzy_match_score=98.0,
            credibility_penalty=-20,
            meter_delta=-5.0,
            verification_strength=0.25,
            rationale="Omitted adjacent caveat explicitly stating observational designs cannot prove causality.",
            context_diff=ContextDiff(
                window_text=(
                    "...associated with a 12% lower hazard of all-cause mortality. "
                    "However, the authors emphasized that observational designs cannot prove causality..."
                ),
                quote_start=3,
                quote_end=61,
                omitted_sentence="However, the authors emphasized that observational designs cannot prove causality.",
                omitted_start=63,
                omitted_end=145,
                contradiction_reason="Directly refutes the lawyer's causal claim.",
            ),
        ),
        is_admitted=False,
        is_struck=True,
    )
    ruling = JuryRuling(
        consensus=JuryConsensus.SPLIT,
        final_verdict=VerdictLabel.SUPPORTED,
        avg_confidence=0.76,
        final_meter_score=62.5,
        votes=[
            JurorVote(
                juror_id="juror_1",
                model_id="openai/gpt-oss-120b",
                model_family="OpenAI GPT-OSS",
                verdict=VerdictLabel.SUPPORTED,
                confidence=0.82,
                decisive_exhibit_ids=["EX-P1"],
                one_line_reasoning="Consistent inverse association across large cohorts supports the directional claim.",
            ),
            JurorVote(
                juror_id="juror_2",
                model_id="qwen/qwen3.8-27b",
                model_family="Alibaba Qwen",
                verdict=VerdictLabel.SUPPORTED,
                confidence=0.78,
                decisive_exhibit_ids=["EX-P1"],
                one_line_reasoning="Observational evidence supports lower mortality association at 2-4 cups/day.",
            ),
            JurorVote(
                juror_id="juror_3",
                model_id="google/gemma-4-26b-a4b-it:free",
                model_family="Google Gemma",
                verdict=VerdictLabel.UNVERIFIABLE,
                confidence=0.68,
                decisive_exhibit_ids=["EX-P2"],
                one_line_reasoning="Word 'reduces' implies causality not established by observational cohorts.",
            ),
        ],
    )

    events = [
        SSEEvent(event="docket_ready", trial_id=trial_id, data={"total_sources": 4, "ok_sources": 2}),
        SSEEvent(event="exhibit_admitted", trial_id=trial_id, data={"exhibit": admitted_exhibit.model_dump(mode="json")}),
        SSEEvent(
            event="exhibit_struck",
            trial_id=trial_id,
            data={
                "exhibit": struck_exhibit.model_dump(mode="json"),
                "credibility": CredibilityLedger(prosecution=80, prosecution_strikes=1).model_dump(mode="json"),
            },
        ),
        SSEEvent(event="jury_ruling", trial_id=trial_id, data={"ruling": ruling.model_dump(mode="json")}),
    ]

    async def _stream() -> AsyncIterator[str]:
        for idx, evt in enumerate(events):
            if idx > 0 and delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
            yield evt.to_sse_wire()

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers=dict(SSE_STREAM_HEADERS),
    )
