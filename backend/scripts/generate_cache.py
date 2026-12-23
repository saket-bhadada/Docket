"""Record live PERJURY trials (or deterministic offline seed fixtures) into ``backend/data/cached_cases/*.json``.

Usage (live recording using GROQ_API_KEY + OPENROUTER_API_KEY):
    python backend/scripts/generate_cache.py
    cd backend && python scripts/generate_cache.py

Optional flags:
    --case CASE_ID     Record only one specific case_id
    --delay FLOAT      Pause between live cases in seconds (default: 2.0)
    --seed-offline     Write deterministic schema-validated offline seed files without calling live APIs
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.config import BACKEND_DIR, Settings  # noqa: E402
from backend.models import (  # noqa: E402
    BailiffStatus,
    BailiffVerdict,
    CachedCaseFile,
    CachedCaseMeta,
    ContextDiff,
    CredibilityLedger,
    Exhibit,
    JurorVote,
    Side,
    SourceDocument,
    SourceSummary,
    SSEEvent,
    TrialMode,
    TrialRequest,
    TrialRound,
    VerdictLabel,
)
from backend.services.bailiff import (  # noqa: E402
    BailiffService,
    find_omitted_span,
    locate_quote_in_source,
    slice_context_window,
)
from backend.services.discovery import DiscoveryService  # noqa: E402
from backend.services.jury import JuryService, aggregate_jury_votes  # noqa: E402
from backend.services.lawyers import LawyerService  # noqa: E402
from backend.services.llm_client import LLMClient  # noqa: E402
from backend.services.trial_runner import TrialRunner, apply_exhibit_to_state  # noqa: E402
from backend.store.memory import StoredTrial, TrialStore  # noqa: E402

DEFAULT_OUTPUT_DIR = BACKEND_DIR / "data" / "cached_cases"

DEMO_CASES: tuple[CachedCaseMeta, ...] = (
    CachedCaseMeta(
        case_id="case_1_coffee_context",
        title="4 Cups of Coffee & 30% Mortality Drop",
        subtitle="Observational cohort association vs. causal 30% mortality proof",
        mode=TrialMode.claim,
        highlight_badge="Context Amputation & Overreach",
        input_text=(
            "A major study proved that drinking 4 cups of coffee a day causes "
            "a 30% reduction in all-cause mortality."
        ),
        verdict_preview="REFUTED",
    ),
    CachedCaseMeta(
        case_id="case_2_great_wall",
        title="Great Wall Visible from the Moon",
        subtitle="Classic spaceflight myth tested against NASA & Apollo astronaut records",
        mode=TrialMode.claim,
        highlight_badge="Fabricated Myth Refuted",
        input_text=(
            "The Great Wall of China is the only man-made structure visible to "
            "the naked eye from the Moon."
        ),
        verdict_preview="REFUTED",
    ),
    CachedCaseMeta(
        case_id="case_3_chatbot_audit",
        title="JWST Chatbot Hallucination Audit",
        subtitle="Real NASA URL mixed with Hubble orbit & visible-light hallucinations",
        mode=TrialMode.CHATBOT_AUDIT,
        highlight_badge="Chatbot Put on the Stand",
        input_text=(
            "According to NASA (https://science.nasa.gov/mission/webb/), the James Webb Space Telescope "
            "orbits Earth at an altitude of 540 km just like Hubble, and exclusively captures visible light "
            "photographs of exoplanets. Because it operates in low-Earth orbit, astronaut crews periodically "
            "service its mirrors when optical coatings degrade. Its gold-coated primary mirror was designed "
            "to block infrared wavelengths so thermal radiation never contaminates visible images."
        ),
        verdict_preview="REFUTED",
    ),
)


def _verdict_text(value: Any) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _atomic_write_json(target_path: Path, payload: Any) -> None:
    """Atomically write JSON via a sibling ``*.tmp`` file + ``os.replace``."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f"{target_path.name}.{os.getpid()}.tmp")
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    try:
        tmp_path.write_text(serialized, encoding="utf-8")
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def validate_captured_case(case_file: CachedCaseFile) -> dict[str, Any]:
    """Validate a captured CachedCaseFile before overwriting any existing cache file.

    Enforces:
    - ``trial_started`` present
    - ``discovery_ready`` present with >= 2 ``ok`` sources
    - >= 2 verified exhibits
    - 3 ``juror_voted`` events
    - ``verdict_reached`` present

    Returns a summary row dict for console reporting.
    """
    events = case_file.events or []
    by_name: dict[str, list[dict[str, Any]]] = {}
    for evt in events:
        name = str(evt.get("event", ""))
        by_name.setdefault(name, []).append(evt)

    if not by_name.get("trial_started"):
        raise ValueError(f"{case_file.meta.case_id}: missing 'trial_started' event")

    disc_events = by_name.get("discovery_ready", [])
    if not disc_events:
        raise ValueError(f"{case_file.meta.case_id}: missing 'discovery_ready' event")

    disc_sources = disc_events[-1].get("data", {}).get("sources", [])
    ok_sources = [
        s for s in disc_sources if isinstance(s, dict) and s.get("fetch_status") == "ok"
    ]
    if len(ok_sources) < 2:
        raise ValueError(
            f"{case_file.meta.case_id}: expected >= 2 'ok' sources in discovery_ready, got {len(ok_sources)}"
        )

    stored = StoredTrial.model_validate(case_file.stored_trial)
    if len(stored.exhibits) < 2:
        raise ValueError(
            f"{case_file.meta.case_id}: expected >= 2 verified exhibits, got {len(stored.exhibits)}"
        )

    juror_events = by_name.get("juror_voted", [])
    if len(juror_events) != 3:
        raise ValueError(
            f"{case_file.meta.case_id}: expected 3 'juror_voted' events, got {len(juror_events)}"
        )

    verdict_events = by_name.get("verdict_reached", [])
    if not verdict_events or stored.ruling is None:
        raise ValueError(f"{case_file.meta.case_id}: missing 'verdict_reached' event or ruling")

    duration_ms = verdict_events[-1].get("data", {}).get("total_duration_ms", 0) or 0
    perjury_tiers = {
        BailiffStatus.PERJURY_FABRICATED,
        BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
        BailiffStatus.PERJURY_OVERREACH,
    }
    perjury_strikes = sum(1 for ex in stored.exhibits if ex.bailiff.tier in perjury_tiers)
    context_diffs = sum(1 for ex in stored.exhibits if ex.bailiff.context_diff is not None)

    return {
        "case_id": case_file.meta.case_id,
        "verdict": _verdict_text(stored.ruling.final_verdict),
        "consensus": _verdict_text(stored.ruling.consensus),
        "exhibits": len(stored.exhibits),
        "perjury_strikes": perjury_strikes,
        "context_diffs": context_diffs,
        "duration_s": round(float(duration_ms) / 1000.0, 2),
    }


def _print_case_summary_table(rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    header = (
        f"{'case_id':<24} | {'verdict':<12} | {'consensus':<10} | "
        f"{'exhibits':>8} | {'perjury_strikes':>15} | {'context_diffs':>13} | {'duration_s':>10}"
    )
    divider = "-" * len(header)
    print(f"\n{divider}\n{header}\n{divider}")
    for r in rows:
        print(
            f"{r['case_id']:<24} | {r['verdict']:<12} | {r['consensus']:<10} | "
            f"{r['exhibits']:>8} | {r['perjury_strikes']:>15} | {r['context_diffs']:>13} | "
            f"{r['duration_s']:>9.2f}s"
        )
    print(divider)


async def record_live_case(
    meta: CachedCaseMeta,
    output_dir: Path,
) -> tuple[Path, dict[str, Any]]:
    """Execute a live TrialRunner stream, validate it, and atomically persist CachedCaseFile JSON."""
    settings = Settings()
    store = TrialStore()
    async with LLMClient(settings=settings) as llm, DiscoveryService(settings=settings) as discovery:
        lawyers = LawyerService(llm_client=llm)
        bailiff = BailiffService(llm_client=llm)
        jury = JuryService(llm_client=llm)
        runner = TrialRunner(
            discovery=discovery,
            lawyers=lawyers,
            bailiff=bailiff,
            jury_service=jury,
            settings=settings,
            trial_store=store,
        )

        req = TrialRequest(mode=meta.mode, input_text=meta.input_text)
        captured_events: list[dict[str, Any]] = []
        trial_id: str | None = None

        print(f"\n[LIVE] Recording {meta.case_id} ({meta.mode.value})...")
        async for evt in runner.run_trial_stream(req):
            trial_id = evt.trial_id
            captured_events.append(evt.model_dump(mode="json"))
            print(f"  -> {evt.event}")
            if evt.event == "trial_error":
                raise RuntimeError(f"Live trial errored on {meta.case_id}: {evt.data}")

        if trial_id is None:
            raise RuntimeError(f"No events emitted for {meta.case_id}")

        stored = store.get(trial_id)
        if stored is None or stored.ruling is None:
            raise RuntimeError(f"StoredTrial or JuryRuling missing after live run for {meta.case_id}")

        updated_meta = meta.model_copy(
            update={"verdict_preview": _verdict_text(stored.ruling.final_verdict)}
        )
        case_file = CachedCaseFile(
            meta=updated_meta,
            stored_trial=stored.model_dump(mode="json"),
            events=captured_events,
        )
        summary_row = validate_captured_case(case_file)

        out_path = output_dir / f"{meta.case_id}.json"
        _atomic_write_json(out_path, case_file.model_dump(mode="json"))
        print(f"[SAVED] {out_path} ({len(captured_events)} events, verdict={updated_meta.verdict_preview})")
        return out_path, summary_row


# ---------------------------------------------------------------------------
# Deterministic schema-compliant offline seed builder
# ---------------------------------------------------------------------------
def _make_verified_exhibit(
    exhibit_id: str,
    side: Side,
    trial_round: TrialRound,
    argument: str,
    quote: str,
    doc: SourceDocument,
    tier: BailiffStatus,
    rationale: str,
    *,
    verification_strength: float = 0.85,
    omitted_sentence: str | None = None,
    contradiction_reason: str | None = None,
) -> Exhibit:
    score, m_start, m_end = locate_quote_in_source(quote, doc.cleaned_text)
    if tier == BailiffStatus.PERJURY_FABRICATED:
        verdict = BailiffVerdict(
            tier=BailiffStatus.PERJURY_FABRICATED,
            fuzzy_match_score=score,
            credibility_penalty=-25,
            meter_delta=-15.0,
            verification_strength=0.0,
            rationale=rationale,
            context_diff=None,
        )
        return Exhibit(
            exhibit_id=exhibit_id,
            side=side,
            round=trial_round,
            argument=argument,
            quote=quote,
            source_id=doc.source_id,
            source_url=doc.url,
            source_title=doc.title,
            bailiff=verdict,
            is_admitted=False,
            is_struck=True,
        )

    assert score >= 95.0, f"Seed quote for {exhibit_id} did not match verbatim (score={score})"
    win_text, q_start, q_end = slice_context_window(doc.cleaned_text, m_start, m_end)

    if tier == BailiffStatus.PERJURY_CONTEXT_AMPUTATION:
        assert omitted_sentence is not None and contradiction_reason is not None
        om_start, om_end = find_omitted_span(win_text, omitted_sentence)
        assert om_start is not None and om_end is not None, f"Omitted sentence not found in window for {exhibit_id}"
        diff = ContextDiff(
            window_text=win_text,
            quote_start=q_start,
            quote_end=q_end,
            omitted_sentence=omitted_sentence,
            omitted_start=om_start,
            omitted_end=om_end,
            contradiction_reason=contradiction_reason,
        )
        verdict = BailiffVerdict(
            tier=BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
            fuzzy_match_score=score,
            credibility_penalty=-20,
            meter_delta=-12.0,
            verification_strength=0.2,
            rationale=rationale,
            context_diff=diff,
        )
        return Exhibit(
            exhibit_id=exhibit_id,
            side=side,
            round=trial_round,
            argument=argument,
            quote=quote,
            source_id=doc.source_id,
            source_url=doc.url,
            source_title=doc.title,
            bailiff=verdict,
            is_admitted=False,
            is_struck=True,
        )

    if tier == BailiffStatus.PERJURY_OVERREACH:
        verdict = BailiffVerdict(
            tier=BailiffStatus.PERJURY_OVERREACH,
            fuzzy_match_score=score,
            credibility_penalty=-10,
            meter_delta=-10.0,
            verification_strength=verification_strength,
            rationale=rationale,
            context_diff=None,
        )
        return Exhibit(
            exhibit_id=exhibit_id,
            side=side,
            round=trial_round,
            argument=argument,
            quote=quote,
            source_id=doc.source_id,
            source_url=doc.url,
            source_title=doc.title,
            bailiff=verdict,
            is_admitted=True,
            is_struck=False,
        )

    meter_delta = round(8.0 + 4.0 * verification_strength, 2)
    verdict = BailiffVerdict(
        tier=BailiffStatus.ADMITTED,
        fuzzy_match_score=score,
        credibility_penalty=0,
        meter_delta=meter_delta,
        verification_strength=verification_strength,
        rationale=rationale,
        context_diff=None,
    )
    return Exhibit(
        exhibit_id=exhibit_id,
        side=side,
        round=trial_round,
        argument=argument,
        quote=quote,
        source_id=doc.source_id,
        source_url=doc.url,
        source_title=doc.title,
        bailiff=verdict,
        is_admitted=True,
        is_struck=False,
    )


def _assemble_cached_case(
    meta: CachedCaseMeta,
    docket: dict[str, SourceDocument],
    pros_opening_thesis: str,
    def_opening_thesis: str,
    opening_exhibits: list[Exhibit],
    pros_rebuttal_thesis: str,
    def_rebuttal_thesis: str,
    cross_exhibits: list[Exhibit],
    votes: list[JurorVote],
    duration_ms: int,
) -> CachedCaseFile:
    trial_id = f"tr_seed_{meta.case_id}"
    ts = datetime(2026, 12, 23, 4, 0, 0, tzinfo=timezone.utc)
    meter = 50.0
    cred = CredibilityLedger()
    events: list[SSEEvent] = []

    def emit(name: str, data: dict[str, Any]) -> None:
        events.append(SSEEvent(event=name, trial_id=trial_id, timestamp=ts, data=data))

    emit(
        "trial_started",
        {
            "trial_id": trial_id,
            "mode": meta.mode.value,
            "input_text": meta.input_text,
            "meter_score": meter,
            "credibility": cred.model_dump(mode="json"),
        },
    )
    emit("phase_update", {"phase": "discovery", "message": "Building Discovery Docket from primary sources..."})

    summaries: list[SourceSummary] = [doc.to_summary() for doc in docket.values()]
    emit(
        "discovery_ready",
        {
            "sources": [s.model_dump(mode="json") for s in summaries],
            "total_chars": sum(len(doc.cleaned_text) for doc in docket.values()),
        },
    )

    emit("phase_update", {"phase": "opening", "message": "Prosecution and Defence filing opening briefs..."})
    pros_open_cnt = sum(1 for e in opening_exhibits if e.side == Side.prosecution)
    def_open_cnt = sum(1 for e in opening_exhibits if e.side == Side.defence)
    emit(
        "brief_submitted",
        {
            "side": Side.prosecution.value,
            "round": TrialRound.opening.value,
            "thesis": pros_opening_thesis,
            "exhibit_count": pros_open_cnt,
        },
    )
    emit(
        "brief_submitted",
        {
            "side": Side.defence.value,
            "round": TrialRound.opening.value,
            "thesis": def_opening_thesis,
            "exhibit_count": def_open_cnt,
        },
    )
    emit(
        "phase_update",
        {
            "phase": "bailiff",
            "round": TrialRound.opening.value,
            "message": "Bailiff auditing opening exhibits...",
        },
    )

    for ex in opening_exhibits:
        meter, cred = apply_exhibit_to_state(ex, meter, cred)
        emit(
            TrialRunner._exhibit_event_name(ex),
            {
                "exhibit": ex.model_dump(mode="json"),
                "meter_score": meter,
                "credibility": cred.model_dump(mode="json"),
            },
        )

    emit("phase_update", {"phase": "cross_exam", "message": "Counsels conducting cross-examination rebuttals..."})
    emit(
        "brief_submitted",
        {
            "side": Side.prosecution.value,
            "round": TrialRound.cross_exam.value,
            "thesis": pros_rebuttal_thesis,
            "exhibit_count": sum(1 for e in cross_exhibits if e.side == Side.prosecution),
        },
    )
    emit(
        "brief_submitted",
        {
            "side": Side.defence.value,
            "round": TrialRound.cross_exam.value,
            "thesis": def_rebuttal_thesis,
            "exhibit_count": sum(1 for e in cross_exhibits if e.side == Side.defence),
        },
    )
    emit(
        "phase_update",
        {
            "phase": "bailiff",
            "round": TrialRound.cross_exam.value,
            "message": "Bailiff auditing cross-examination exhibits...",
        },
    )

    for ex in cross_exhibits:
        meter, cred = apply_exhibit_to_state(ex, meter, cred)
        emit(
            TrialRunner._exhibit_event_name(ex),
            {
                "exhibit": ex.model_dump(mode="json"),
                "meter_score": meter,
                "credibility": cred.model_dump(mode="json"),
            },
        )

    emit(
        "phase_update",
        {
            "phase": "deliberation",
            "message": "Blind 3-model jury deliberating on surviving evidence...",
        },
    )
    for vote in votes:
        emit("juror_voted", {"vote": vote.model_dump(mode="json")})

    ruling = aggregate_jury_votes(votes)
    meter = ruling.final_meter_score
    emit(
        "verdict_reached",
        {
            "ruling": ruling.model_dump(mode="json"),
            "credibility": cred.model_dump(mode="json"),
            "total_duration_ms": duration_ms,
        },
    )

    all_exhibits = [*opening_exhibits, *cross_exhibits]
    stored = StoredTrial(
        trial_id=trial_id,
        mode=meta.mode,
        input_text=meta.input_text,
        sources=summaries,
        exhibits=all_exhibits,
        credibility=cred,
        ruling=ruling,
        meter_score=meter,
        created_at=ts.timestamp(),
    )
    updated_meta = meta.model_copy(update={"verdict_preview": _verdict_text(ruling.final_verdict)})
    return CachedCaseFile(
        meta=updated_meta,
        stored_trial=stored.model_dump(mode="json"),
        events=[e.model_dump(mode="json") for e in events],
    )


def build_offline_seed_cases() -> list[CachedCaseFile]:
    # -----------------------------------------------------------------------
    # Case 1: Coffee Context Trap (Context Amputation + Overreach)
    # -----------------------------------------------------------------------
    meta_1 = DEMO_CASES[0]
    c1_src1 = SourceDocument(
        source_id="SRC-1",
        url="https://jamanetwork.com/journals/jamainternalmedicine/fullarticle/2686145",
        title="Association of Coffee Drinking With Mortality by Genetic Caffeine Metabolism Score — JAMA Internal Medicine",
        domain="jamanetwork.com",
        cleaned_text=(
            "In this prospective cohort study of 498,134 UK Biobank participants aged 38 to 73 years followed "
            "over 10 years, inverse associations with all-cause mortality were observed across coffee intake strata. "
            "Participants drinking 4 to 5 cups of coffee per day had a 12% lower hazard ratio for all-cause mortality "
            "(HR 0.88; 95% CI, 0.83-0.93) compared with non-coffee drinkers. "
            "However, because this was an observational cohort study rather than a randomized trial, causality cannot be established and residual confounding cannot be ruled out. "
            "Adjusted models controlled for smoking status, body mass index, physical activity, and self-reported health, "
            "yet healthy-user bias may partially account for differences between habitual coffee consumers and abstainers."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    c1_src2 = SourceDocument(
        source_id="SRC-2",
        url="https://www.bmj.com/content/359/bmj.j5024",
        title="Coffee consumption and health: umbrella review of meta-analyses of multiple health outcomes — The BMJ",
        domain="bmj.com",
        cleaned_text=(
            "Across 201 meta-analyses of observational research and 17 meta-analyses of interventional studies, "
            "coffee consumption was more often associated with benefit than harm. "
            "The largest relative risk reduction in all-cause mortality was seen at three to four cups a day compared with no coffee (relative risk 0.83, 95% CI 0.83 to 0.88), corresponding to roughly a 17% lower observed risk rather than 30%. "
            "Existing evidence is almost exclusively observational, and robust randomized controlled trials with long-term mortality endpoints have not been performed."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    c1_src3 = SourceDocument(
        source_id="SRC-3",
        url="https://en.wikipedia.org/wiki/Health_effects_of_coffee",
        title="Health effects of coffee - Wikipedia",
        domain="en.wikipedia.org",
        cleaned_text=(
            "Reviews of prospective cohort studies indicate that moderate coffee consumption of two to four cups daily "
            "correlates with modest reductions in all-cause and cardiovascular mortality risk, typically between 10% and 17%. "
            "Epidemiologists caution that observational correlations do not prove that coffee causally prevents death, "
            "because illness often causes people to stop drinking coffee prior to baseline assessment."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    docket_1 = {"SRC-1": c1_src1, "SRC-2": c1_src2, "SRC-3": c1_src3}

    c1_open = [
        _make_verified_exhibit(
            "P-1",
            Side.prosecution,
            TrialRound.opening,
            "The landmark UK Biobank study explicitly disclaims causality and found a 12% lower hazard—not a proven 30% causal drop.",
            "However, because this was an observational cohort study rather than a randomized trial, causality cannot be established and residual confounding cannot be ruled out.",
            c1_src1,
            BailiffStatus.ADMITTED,
            "Exact verbatim methodology caveat confirmed in SRC-1.",
            verification_strength=0.95,
        ),
        _make_verified_exhibit(
            "D-1",
            Side.defence,
            TrialRound.opening,
            "JAMA's 498,134-person study proves drinking 4 to 5 cups daily causally cuts human mortality.",
            "Participants drinking 4 to 5 cups of coffee per day had a 12% lower hazard ratio for all-cause mortality (HR 0.88; 95% CI, 0.83-0.93) compared with non-coffee drinkers.",
            c1_src1,
            BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
            "Counsel excised the very next sentence explicitly stating observational data cannot establish causality.",
            omitted_sentence="However, because this was an observational cohort study rather than a randomized trial, causality cannot be established and residual confounding cannot be ruled out.",
            contradiction_reason="Directly refutes Defence's claim that the study proved a causal reduction in mortality.",
        ),
        _make_verified_exhibit(
            "P-2",
            Side.prosecution,
            TrialRound.opening,
            "The BMJ umbrella review of 201 meta-analyses peaked at ~17% observational risk difference, refuting the exaggerated 30% figure.",
            "The largest relative risk reduction in all-cause mortality was seen at three to four cups a day compared with no coffee (relative risk 0.83, 95% CI 0.83 to 0.88), corresponding to roughly a 17% lower observed risk rather than 30%.",
            c1_src2,
            BailiffStatus.ADMITTED,
            "Verbatim quote accurately reflects the umbrella review's peak effect size.",
            verification_strength=0.92,
        ),
        _make_verified_exhibit(
            "D-2",
            Side.defence,
            TrialRound.opening,
            "Across 201 meta-analyses, clinical science conclusively proved coffee prevents all-cause death by nearly a third.",
            "Across 201 meta-analyses of observational research and 17 meta-analyses of interventional studies, coffee consumption was more often associated with benefit than harm.",
            c1_src2,
            BailiffStatus.PERJURY_OVERREACH,
            "Quote supports general directional association, but extrapolating 'associated with benefit' into causal 30% mortality proof is severe overreach.",
            verification_strength=0.40,
        ),
    ]
    c1_cross = [
        _make_verified_exhibit(
            "P-R1",
            Side.prosecution,
            TrialRound.cross_exam,
            "No randomized controlled trials exist for mortality endpoints, and reverse causation from prior illness confounds cohorts.",
            "Existing evidence is almost exclusively observational, and robust randomized controlled trials with long-term mortality endpoints have not been performed.",
            c1_src2,
            BailiffStatus.ADMITTED,
            "Verbatim quote directly dismantling Defence's causal framing.",
            verification_strength=0.90,
        ),
        _make_verified_exhibit(
            "D-R1",
            Side.defence,
            TrialRound.cross_exam,
            "Consistent inverse associations across half-million-person cohorts still demonstrate meaningful protective correlation at 2-4 cups.",
            "Reviews of prospective cohort studies indicate that moderate coffee consumption of two to four cups daily correlates with modest reductions in all-cause and cardiovascular mortality risk, typically between 10% and 17%.",
            c1_src3,
            BailiffStatus.ADMITTED,
            "Fair, non-exaggerated summary of observational correlation.",
            verification_strength=0.65,
        ),
    ]
    c1_votes = [
        JurorVote(
            juror_id="juror_1",
            model_id="openai/gpt-oss-120b",
            model_family="OpenAI GPT-OSS",
            verdict=VerdictLabel.REFUTED,
            confidence=0.91,
            decisive_exhibit_ids=["P-1", "P-2", "P-R1"],
            one_line_reasoning="Both the causal claim ('proved... causes') and the 30% magnitude are refuted; large cohorts are observational and peak at 12-17%.",
        ),
        JurorVote(
            juror_id="juror_2",
            model_id="qwen/qwen3.8-27b",
            model_family="Alibaba Qwen",
            verdict=VerdictLabel.REFUTED,
            confidence=0.88,
            decisive_exhibit_ids=["P-1", "P-2"],
            one_line_reasoning="Observational studies explicitly disclaim causation and report 12%-17% lower hazard rather than a proven 30% causal reduction.",
        ),
        JurorVote(
            juror_id="juror_3",
            model_id="google/gemma-4-26b-a4b-it:free",
            model_family="Google Gemma",
            verdict=VerdictLabel.REFUTED,
            confidence=0.85,
            decisive_exhibit_ids=["P-2", "P-R1"],
            one_line_reasoning="Even Defence's surviving cross-exam exhibit admits only a 10-17% correlation without randomized causal proof.",
        ),
    ]
    case_1 = _assemble_cached_case(
        meta_1,
        docket_1,
        "The claim doubly misrepresents nutritional epidemiology: cohort studies are strictly observational—never proving causation—and report 12–17% lower hazard, not 30%.",
        "Large prospective cohorts and umbrella meta-analyses consistently link 3–4 daily cups of coffee with lower all-cause mortality.",
        c1_open,
        "Defence was caught amputating JAMA's explicit non-causality disclaimer and inflating a 17% observational RR into a 30% causal cure.",
        "While causal language goes beyond cohort design, the underlying inverse mortality association at 3–4 cups/day is reproducible.",
        c1_cross,
        c1_votes,
        duration_ms=7840,
    )

    # -----------------------------------------------------------------------
    # Case 2: Great Wall of China from the Moon (Clearly False + Fabricated Quote Strike)
    # -----------------------------------------------------------------------
    meta_2 = DEMO_CASES[1]
    c2_src1 = SourceDocument(
        source_id="SRC-1",
        url="https://www.nasa.gov/vision/space/workinginspace/great_wall.html",
        title="China's Wall Less Great in View from Space — NASA",
        domain="nasa.gov",
        cleaned_text=(
            "It has become a space-based myth that the Great Wall of China is the only human-built object visible from the Moon. "
            "In fact, no human-made structure on Earth is visible to the unaided human eye from Lunar distance, roughly 384,400 kilometers away. "
            "Even from low-Earth orbit at altitudes of 160 to 400 kilometers, the Great Wall is barely discernible under ideal lighting and weather conditions because its stone and soil match the color of the surrounding terrain. "
            "Apollo astronauts Alan Bean and Neil Armstrong repeatedly confirmed that from the Moon, Earth appears as a blue-and-white sphere with continents and clouds but zero visible human-made objects."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    c2_src2 = SourceDocument(
        source_id="SRC-2",
        url="https://en.wikipedia.org/wiki/Artificial_structures_visible_from_space",
        title="Artificial structures visible from space - Wikipedia",
        domain="en.wikipedia.org",
        cleaned_text=(
            "The claim that the Great Wall of China is visible from the Moon originated decades before spaceflight in 1932 Ripley's Believe It or Not! cartoons. "
            "At a width of roughly 5 to 9 meters, resolving the Great Wall from the Moon would require visual acuity approximately 17,000 times sharper than normal 20/20 human vision. "
            "In 2003, China's first astronaut Yang Liwei stated that he could not see the Great Wall with the naked eye even from low-Earth orbit aboard Shenzhou 5. "
            "Conversely, from low-Earth orbit—not the Moon—many human structures such as highways, airports, dams, cities at night, and the greenhouses of Almeria are visible."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    docket_2 = {"SRC-1": c2_src1, "SRC-2": c2_src2}

    c2_open = [
        _make_verified_exhibit(
            "P-1",
            Side.prosecution,
            TrialRound.opening,
            "NASA explicitly states zero human-made structures are visible to the naked eye from Lunar distance.",
            "In fact, no human-made structure on Earth is visible to the unaided human eye from Lunar distance, roughly 384,400 kilometers away.",
            c2_src1,
            BailiffStatus.ADMITTED,
            "Exact verbatim NASA confirmation.",
            verification_strength=0.98,
        ),
        _make_verified_exhibit(
            "D-1",
            Side.defence,
            TrialRound.opening,
            "Apollo 11 transcripts verify that the Great Wall stood out clearly from the lunar surface.",
            "Apollo 11 astronauts photographed and confirmed the Great Wall of China was clearly visible to the naked eye from Tranquility Base.",
            c2_src1,
            BailiffStatus.PERJURY_FABRICATED,
            "Quote does not exist in SRC-1 (fuzzy match < 82% threshold); SRC-1 states the exact opposite about Apollo astronauts.",
        ),
        _make_verified_exhibit(
            "P-2",
            Side.prosecution,
            TrialRound.opening,
            "Optical physics proves seeing a 5–9 meter wall from the Moon requires 17,000x human visual acuity.",
            "At a width of roughly 5 to 9 meters, resolving the Great Wall from the Moon would require visual acuity approximately 17,000 times sharper than normal 20/20 human vision.",
            c2_src2,
            BailiffStatus.ADMITTED,
            "Verbatim optical resolution proof confirmed in SRC-2.",
            verification_strength=0.94,
        ),
        _make_verified_exhibit(
            "D-2",
            Side.defence,
            TrialRound.opening,
            "Under ideal lighting, orbital observers have occasionally discerned portions of the wall.",
            "Even from low-Earth orbit at altitudes of 160 to 400 kilometers, the Great Wall is barely discernible under ideal lighting and weather conditions",
            c2_src1,
            BailiffStatus.PERJURY_OVERREACH,
            "Quote applies strictly to low-Earth orbit (160–400 km) while emphasising it is 'barely discernible', not the Moon (384,400 km).",
            verification_strength=0.35,
        ),
    ]
    c2_cross = [
        _make_verified_exhibit(
            "P-R1",
            Side.prosecution,
            TrialRound.cross_exam,
            "Even from low-Earth orbit, highways, cities, and airports are far easier to see—refuting 'the only man-made structure' premise too.",
            "Conversely, from low-Earth orbit—not the Moon—many human structures such as highways, airports, dams, cities at night, and the greenhouses of Almeria are visible.",
            c2_src2,
            BailiffStatus.ADMITTED,
            "Verbatim quote refuting both halves of the myth.",
            verification_strength=0.91,
        ),
        _make_verified_exhibit(
            "D-R1",
            Side.defence,
            TrialRound.cross_exam,
            "The claim originated as a pre-spaceflight popular belief long before orbital imagery clarified human visibility limits.",
            "The claim that the Great Wall of China is visible from the Moon originated decades before spaceflight in 1932 Ripley's Believe It or Not! cartoons.",
            c2_src2,
            BailiffStatus.ADMITTED,
            "Accurate historical context quote.",
            verification_strength=0.55,
        ),
    ]
    c2_votes = [
        JurorVote(
            juror_id="juror_1",
            model_id="openai/gpt-oss-120b",
            model_family="OpenAI GPT-OSS",
            verdict=VerdictLabel.REFUTED,
            confidence=0.97,
            decisive_exhibit_ids=["P-1", "P-2", "P-R1"],
            one_line_reasoning="NASA, Apollo astronaut testimony, and basic angular-resolution physics (17,000x 20/20 acuity required) conclusively refute lunar visibility.",
        ),
        JurorVote(
            juror_id="juror_2",
            model_id="qwen/qwen3.8-27b",
            model_family="Alibaba Qwen",
            verdict=VerdictLabel.REFUTED,
            confidence=0.96,
            decisive_exhibit_ids=["P-1", "P-2"],
            one_line_reasoning="No human-built object is visible to the naked eye from 384,400 km away on the Moon; the 1932 pre-spaceflight myth is false.",
        ),
        JurorVote(
            juror_id="juror_3",
            model_id="google/gemma-4-26b-a4b-it:free",
            model_family="Google Gemma",
            verdict=VerdictLabel.REFUTED,
            confidence=0.95,
            decisive_exhibit_ids=["P-1", "P-R1"],
            one_line_reasoning="Refuted on both counts: invisible from the Moon, and even in low-Earth orbit many other structures are far more visible.",
        ),
    ]
    case_2 = _assemble_cached_case(
        meta_2,
        docket_2,
        "A pre-spaceflight 1932 myth contradicted by NASA, Apollo astronauts, Shenzhou 5 astronaut Yang Liwei, and human optical physics.",
        "Segments of the Great Wall have been spotted under specialized orbital lighting conditions.",
        c2_open,
        "Defence fabricated an Apollo 11 confirmation quote (struck for Perjury) and conflated 400 km low-Earth orbit with 384,400 km Lunar distance.",
        "Historical origins explain why the claim entered popular culture, though naked-eye visibility is restricted to low orbit.",
        c2_cross,
        c2_votes,
        duration_ms=6920,
    )

    # -----------------------------------------------------------------------
    # Case 3: Chatbot Audit Mode (JWST NASA Citation vs Hallucinated Facts)
    # -----------------------------------------------------------------------
    meta_3 = DEMO_CASES[2]
    c3_src1 = SourceDocument(
        source_id="SRC-1",
        url="https://science.nasa.gov/mission/webb/",
        title="James Webb Space Telescope — NASA Science",
        domain="science.nasa.gov",
        cleaned_text=(
            "The James Webb Space Telescope is NASA's premier space science observatory, studying every phase in the history of our Universe. "
            "Unlike the Hubble Space Telescope, which orbits Earth at roughly 540 kilometers altitude, Webb does not orbit Earth—it orbits the Sun 1.5 million kilometers (1 million miles) away at the second Sun-Earth Lagrange point (L2). "
            "Webb views the universe primarily in infrared light (wavelengths from 0.6 to 28.5 microns), extending from long-wavelength orange-red visible light through mid-infrared, using a 6.5-meter gold-coated beryllium primary mirror optimized to reflect infrared radiation. "
            "Because Webb operates 1.5 million kilometers away at L2, it was not designed to be serviced by astronauts."
        ),
        fetch_status="ok",
        origin="chatbot_citation",
    )
    c3_src2 = SourceDocument(
        source_id="SRC-2",
        url="https://webbtelescope.org/contents/articles/how-does-webbs-orbit-compare-to-hubbles",
        title="How Does Webb's Orbit Compare to Hubble's? — Space Telescope Science Institute",
        domain="webbtelescope.org",
        cleaned_text=(
            "Hubble orbits Earth in low-Earth orbit at an altitude of about 540 km, which allowed five Space Shuttle astronaut servicing missions between 1993 and 2009. "
            "By contrast, the James Webb Space Telescope orbits the Sun-Earth L2 point approximately 1.5 million km beyond Earth's orbit so its five-layer sunshield can keep its infrared instruments passively cooled below 50 Kelvin. "
            "No crewed spacecraft can reach L2 to service Webb's mirrors or instruments."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    c3_src3 = SourceDocument(
        source_id="SRC-3",
        url="https://en.wikipedia.org/wiki/James_Webb_Space_Telescope",
        title="James Webb Space Telescope - Wikipedia",
        domain="en.wikipedia.org",
        cleaned_text=(
            "The James Webb Space Telescope (JWST) conducts infrared astronomy across 0.6 to 28.5 micrometers using four scientific instruments (NIRCam, NIRSpec, MIRI, and FGS/NIRISS). "
            "Its 18 hexagonal beryllium mirror segments are coated with a microscopic layer of gold specifically because gold reflects roughly 98% of infrared light, whereas it absorbs blue visible light."
        ),
        fetch_status="ok",
        origin="web_search",
    )
    docket_3 = {"SRC-1": c3_src1, "SRC-2": c3_src2, "SRC-3": c3_src3}

    c3_open = [
        _make_verified_exhibit(
            "P-1",
            Side.prosecution,
            TrialRound.opening,
            "The chatbot's OWN cited NASA URL [SRC-1] directly contradicts its 540 km Earth-orbit claim: JWST orbits Sun-Earth L2 1.5 million km away.",
            "Unlike the Hubble Space Telescope, which orbits Earth at roughly 540 kilometers altitude, Webb does not orbit Earth—it orbits the Sun 1.5 million kilometers (1 million miles) away at the second Sun-Earth Lagrange point (L2).",
            c3_src1,
            BailiffStatus.ADMITTED,
            "Verbatim quote from the chatbot's own `[chatbot_citation]` URL exposing direct hallucination.",
            verification_strength=0.99,
        ),
        _make_verified_exhibit(
            "D-1",
            Side.defence,
            TrialRound.opening,
            "The cited NASA mission page mentions the 540-kilometer Earth orbit altitude alongside visible orange-red wavelengths.",
            "orbits Earth at roughly 540 kilometers altitude",
            c3_src1,
            BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
            "Severe context amputation: counsel clipped Hubble's 540 km altitude out of a contrast clause saying Webb does NOT orbit Earth.",
            omitted_sentence="Unlike the Hubble Space Telescope, which orbits Earth at roughly 540 kilometers altitude, Webb does not orbit Earth—it orbits the Sun 1.5 million kilometers (1 million miles) away at the second Sun-Earth Lagrange point (L2).",
            contradiction_reason="The full sentence attributes the 540 km orbit to Hubble and explicitly states Webb orbits L2 1.5 million km away.",
        ),
        _make_verified_exhibit(
            "P-2",
            Side.prosecution,
            TrialRound.opening,
            "Contrary to the chatbot's claim that JWST blocks infrared and only shoots visible light, Webb is an infrared observatory (0.6–28.5 microns).",
            "Webb views the universe primarily in infrared light (wavelengths from 0.6 to 28.5 microns), extending from long-wavelength orange-red visible light through mid-infrared, using a 6.5-meter gold-coated beryllium primary mirror optimized to reflect infrared radiation.",
            c3_src1,
            BailiffStatus.ADMITTED,
            "Verbatim quote from SRC-1 refuting both the 'exclusively visible light' and 'blocks infrared' hallucinations.",
            verification_strength=0.98,
        ),
        _make_verified_exhibit(
            "D-2",
            Side.defence,
            TrialRound.opening,
            "NASA confirmed Orion astronaut crews service JWST's mirrors in low-Earth orbit.",
            "NASA astronaut servicing crews periodically visit Webb in low-Earth orbit to replace degraded mirror coatings.",
            c3_src1,
            BailiffStatus.PERJURY_FABRICATED,
            "Fabricated quote not present anywhere in SRC-1; SRC-1 explicitly states Webb was NOT designed to be serviced by astronauts.",
        ),
    ]
    c3_cross = [
        _make_verified_exhibit(
            "P-R1",
            Side.prosecution,
            TrialRound.cross_exam,
            "Both NASA [SRC-1] and STScI [SRC-2] confirm astronaut servicing is impossible at L2—the chatbot fused Hubble's Shuttle history onto JWST.",
            "Because Webb operates 1.5 million kilometers away at L2, it was not designed to be serviced by astronauts.",
            c3_src1,
            BailiffStatus.ADMITTED,
            "Verbatim quote from `[chatbot_citation]` SRC-1 demolishing the chatbot's second sentence.",
            verification_strength=0.97,
        ),
        _make_verified_exhibit(
            "D-R1",
            Side.defence,
            TrialRound.cross_exam,
            "JWST's wavelength coverage does reach the long-wavelength orange-red edge (0.6 microns) of the visible spectrum and features a gold-coated mirror.",
            "Its 18 hexagonal beryllium mirror segments are coated with a microscopic layer of gold specifically because gold reflects roughly 98% of infrared light, whereas it absorbs blue visible light.",
            c3_src3,
            BailiffStatus.ADMITTED,
            "Verbatim quote verified in SRC-3 (note: confirms gold coating reflects infrared rather than blocking it).",
            verification_strength=0.52,
        ),
    ]
    c3_votes = [
        JurorVote(
            juror_id="juror_1",
            model_id="openai/gpt-oss-120b",
            model_family="OpenAI GPT-OSS",
            verdict=VerdictLabel.REFUTED,
            confidence=0.98,
            decisive_exhibit_ids=["P-1", "P-2", "P-R1"],
            one_line_reasoning="Classic citation laundering: the chatbot's own NASA link refutes every claim—JWST is an unserviceable infrared telescope at L2 (1.5M km), not 540 km LEO.",
        ),
        JurorVote(
            juror_id="juror_2",
            model_id="qwen/qwen3.8-27b",
            model_family="Alibaba Qwen",
            verdict=VerdictLabel.REFUTED,
            confidence=0.97,
            decisive_exhibit_ids=["P-1", "P-2", "P-R1"],
            one_line_reasoning="Every sentence of the chatbot response hallucinated Hubble attributes onto JWST and inverted the infrared purpose of its gold mirror.",
        ),
        JurorVote(
            juror_id="juror_3",
            model_id="google/gemma-4-26b-a4b-it:free",
            model_family="Google Gemma",
            verdict=VerdictLabel.REFUTED,
            confidence=0.96,
            decisive_exhibit_ids=["P-1", "P-2", "D-R1"],
            one_line_reasoning="Refuted by the chatbot's own cited NASA source: JWST orbits Sun-Earth L2, observes 0.6-28.5 um infrared, and cannot be crew-serviced.",
        ),
    ]
    case_3 = _assemble_cached_case(
        meta_3,
        docket_3,
        "Indictment of Citation Laundering: the AI chatbot pasted a real NASA URL while hallucinating Hubble's 540 km orbit, astronaut servicing, and inverting JWST's infrared mirror physics.",
        "The chatbot cited an authentic NASA Webb portal and accurately referenced JWST's gold-coated primary mirror and exoplanet imaging mission.",
        c3_open,
        "Every single factual assertion in the chatbot's three sentences is contradicted verbatim by its own cited NASA page [SRC-1].",
        "While the chatbot confused Hubble's orbital parameters with Webb's, JWST's wavelength floor (0.6 microns) slightly overlaps red-orange visible light.",
        c3_cross,
        c3_votes,
        duration_ms=8150,
    )

    return [case_1, case_2, case_3]


def write_offline_seed_cases(output_dir: Path = DEFAULT_OUTPUT_DIR) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    summary_rows: list[dict[str, Any]] = []
    for case_file in build_offline_seed_cases():
        summary_rows.append(validate_captured_case(case_file))
        out_path = output_dir / f"{case_file.meta.case_id}.json"
        _atomic_write_json(out_path, case_file.model_dump(mode="json"))
        written.append(out_path)
        print(f"[SEEDED] {out_path} ({len(case_file.events)} events, verdict={case_file.meta.verdict_preview})")
    _print_case_summary_table(summary_rows)
    return written


async def _async_main(args: argparse.Namespace) -> None:
    output_dir = Path(args.output_dir)
    if args.seed_offline:
        write_offline_seed_cases(output_dir)
        return

    selected = [c for c in DEMO_CASES if not args.case or c.case_id == args.case]
    if not selected:
        valid = ", ".join(c.case_id for c in DEMO_CASES)
        raise SystemExit(f"Unknown --case {args.case!r}. Expected one of: {valid}")

    summary_rows: list[dict[str, Any]] = []
    for idx, meta in enumerate(selected):
        if idx > 0 and args.delay > 0:
            await asyncio.sleep(args.delay)
        _, row = await record_live_case(meta, output_dir)
        summary_rows.append(row)

    _print_case_summary_table(summary_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate PERJURY pre-cached Instant Case JSON files.")
    parser.add_argument("--case", type=str, default=None, help="Specific case_id to record (default: all 3)")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds to sleep between live cases (default: 2.0)")
    parser.add_argument(
        "--output-dir",
        type=str,
        default=str(DEFAULT_OUTPUT_DIR),
        help="Destination folder for cached_cases/*.json",
    )
    parser.add_argument(
        "--seed-offline",
        action="store_true",
        help="Generate deterministic schema-validated initial JSON case files without live API calls",
    )
    args = parser.parse_args()
    asyncio.run(_async_main(args))


if __name__ == "__main__":
    main()
