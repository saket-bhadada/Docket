"""Async courtroom trial orchestrator & SSE event generator.

Coordinates:
Discovery -> Opening Briefs -> Bailiff Audit -> Cross-Examination -> Bailiff Audit -> (Phase 3 Jury hook)
while updating the transparent 50/50 Verdict Meter and Credibility Ledger.
"""

from __future__ import annotations

from collections import Counter
import logging
import re
import time
import uuid
from typing import TYPE_CHECKING, AsyncGenerator, Optional

from backend.config import Settings
from backend.models import (
    BailiffStatus,
    CredibilityLedger,
    Exhibit,
    JurorVote,
    JuryRuling,
    Side,
    SourceSummary,
    SSEEvent,
    TrialMode,
    TrialRequest,
    TrialRound,
)
from backend.services.bailiff import BailiffService, PendingExhibitItem
from backend.services.discovery import DiscoveryService, distill_search_query, extract_urls_from_text
from backend.services.jury import JuryService
from backend.services.lawyers import LawyerService
from backend.services.llm_client import LLMClient
from backend.store.memory import StoredTrial, TrialStore

if TYPE_CHECKING:
    from backend.services.case_cache import CaseCacheService

logger = logging.getLogger("perjury.trial_runner")

_PERJURY_STRIKE_TIERS = {
    BailiffStatus.PERJURY_FABRICATED,
    BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
    BailiffStatus.PERJURY_OVERREACH,
}

_OBJECTION_EVENT_TIERS = {
    BailiffStatus.PERJURY_FABRICATED,
    BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
    BailiffStatus.PERJURY_OVERREACH,
    BailiffStatus.INADMISSIBLE_UNREACHABLE,
}


# ---------------------------------------------------------------------------
# Pure Verdict Meter & Credibility Ledger state transition
# ---------------------------------------------------------------------------
def apply_exhibit_to_state(
    exhibit: Exhibit,
    meter_score: float,
    credibility: CredibilityLedger,
) -> tuple[float, CredibilityLedger]:
    """Update ``(meter_score, credibility)`` deterministically for one verified exhibit.

    Meter convention:
    - Starts at 50.0.
    - Defence (supporting claim) pulls UP toward 100.0 (direction = +1).
    - Prosecution (challenging claim) pulls DOWN toward 0.0 (direction = -1).
    - Negative ``meter_delta`` (perjury) swings the meter backward against the offending side.
    - Clamped to [5.0, 95.0] and rounded to 1 decimal place.
    """
    direction = 1.0 if exhibit.side == Side.defence else -1.0
    raw_meter = meter_score + (direction * float(exhibit.bailiff.meter_delta))
    new_meter = round(min(95.0, max(5.0, raw_meter)), 1)

    penalty_deduction = abs(int(exhibit.bailiff.credibility_penalty))
    is_perjury_strike = exhibit.bailiff.tier in _PERJURY_STRIKE_TIERS

    pros_score = credibility.prosecution
    def_score = credibility.defence
    pros_strikes = credibility.prosecution_strikes
    def_strikes = credibility.defence_strikes

    if exhibit.side == Side.prosecution:
        pros_score = max(0, min(100, pros_score - penalty_deduction))
        if is_perjury_strike:
            pros_strikes += 1
    else:
        def_score = max(0, min(100, def_score - penalty_deduction))
        if is_perjury_strike:
            def_strikes += 1

    new_credibility = CredibilityLedger(
        prosecution=pros_score,
        defence=def_score,
        prosecution_strikes=pros_strikes,
        defence_strikes=def_strikes,
    )
    return new_meter, new_credibility


def _extract_urls(text: str) -> list[str]:
    return extract_urls_from_text(text)


_WHETHER_OR_RE = re.compile(
    r"^whether\s+(.+?)\s+(is|are)\s+([^?]+?)\s+or\s+([^?]+?)\??$",
    re.IGNORECASE,
)
_IS_ARE_OR_RE = re.compile(
    r"^(is|are|whether)\s+(.+?)\s+or\s+([^?]+?)\??$",
    re.IGNORECASE,
)


def _capitalize_first(s: str) -> str:
    return s[0].upper() + s[1:] if s else s


def normalize_claim_input(text: str, mode: TrialMode) -> tuple[str, Optional[str]]:
    """Normalize binary 'is/are/whether X A or B?' questions into a clear testable claim."""
    cleaned = (text or "").strip()
    if mode != TrialMode.claim or not cleaned:
        return cleaned, None

    # Form 1: "whether <subject> is/are <A> or <B>"
    m_whether = _WHETHER_OR_RE.match(cleaned)
    if m_whether:
        subject = m_whether.group(1).strip()
        verb = m_whether.group(2).lower()
        opt_a = m_whether.group(3).strip().rstrip(".,;!")
        opt_b = m_whether.group(4).strip().rstrip(".,;!")
        if subject and opt_a and opt_b and opt_a.lower() != opt_b.lower():
            normalized = f"{_capitalize_first(subject)} {verb} {opt_a} (not {opt_b})"
            return normalized, f"Normalized question into testable claim: '{normalized}'"

    # Form 2: "Is/Are <subject> <A> or <B>?" (or "whether <subject> <A> or <B>")
    m_bin = _IS_ARE_OR_RE.match(cleaned)
    if m_bin:
        lead = m_bin.group(1).lower()
        verb = "are" if lead == "are" else "is"
        left = m_bin.group(2).strip()
        opt_b = m_bin.group(3).strip().rstrip(".,;!")
        left_words = left.split()
        if len(left_words) >= 2 and opt_b:
            subject = ""
            opt_a = ""
            b_lower = opt_b.lower()
            if b_lower.startswith(("a ", "an ", "the ")):
                for idx in range(len(left_words) - 1, 0, -1):
                    if left_words[idx].lower() in ("a", "an", "the"):
                        subject = " ".join(left_words[:idx]).strip()
                        opt_a = " ".join(left_words[idx:]).strip()
                        break
            if not subject or not opt_a:
                b_len = max(1, len(opt_b.split()))
                take_k = min(b_len, len(left_words) - 2) if len(left_words) >= 3 else 1
                take_k = max(1, take_k)
                subject = " ".join(left_words[:-take_k]).strip()
                opt_a = " ".join(left_words[-take_k:]).strip().rstrip(".,;!")

            subj_words = subject.split()
            if len(subj_words) >= 2 and subj_words[-1].lower() in ("is", "are"):
                verb = subj_words[-1].lower()
                subject = " ".join(subj_words[:-1]).strip()

            if subject and opt_a and opt_a.lower() != opt_b.lower():
                normalized = f"{_capitalize_first(subject)} {verb} {opt_a} (not {opt_b})"
                return normalized, f"Normalized question into testable claim: '{normalized}'"

    return cleaned, None


def _summarize_lawyer_failure(pros_err: str | None, def_err: str | None) -> str:
    combined = " | ".join(filter(None, [pros_err, def_err]))
    lower = combined.lower()
    if "missing_api_key" in lower or "key not set" in lower:
        return (
            "Both AI lawyers failed because GROQ_API_KEY / OPENROUTER_API_KEY are missing or empty in backend/.env."
        )
    if "rate_limited_429" in lower or "429" in lower or "rate limit" in lower:
        return (
            "Both AI lawyers hit provider rate limits (HTTP 429). Wait a few seconds and retry."
        )
    if "validation_failed" in lower or "json" in lower:
        return f"Both AI lawyers failed structured JSON validation: {combined[:260]}"
    if combined:
        return f"Both AI lawyers failed to generate exhibits: {combined[:280]}"
    return "Both Prosecution and Defence failed to submit any verifiable exhibits."


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
class TrialRunner:
    def __init__(
        self,
        discovery: DiscoveryService | None = None,
        lawyers: LawyerService | None = None,
        bailiff: BailiffService | None = None,
        jury_service: JuryService | None = None,
        settings: Settings | None = None,
        trial_store: TrialStore | None = None,
        case_cache: CaseCacheService | None = None,
    ) -> None:
        self._owns_discovery = discovery is None
        self._discovery = discovery or DiscoveryService(settings=settings)

        shared_llm: LLMClient | None = None
        if lawyers is None or bailiff is None:
            shared_llm = LLMClient(settings=settings)
        self._owned_llm = shared_llm

        self._lawyers = lawyers or LawyerService(llm_client=shared_llm)
        self._bailiff = bailiff or BailiffService(llm_client=shared_llm)
        self.jury_service = jury_service
        self.trial_store = trial_store
        self.case_cache = case_cache

    async def aclose(self) -> None:
        if self._owns_discovery:
            await self._discovery.aclose()
        if self._owned_llm is not None:
            await self._owned_llm.aclose()

    @staticmethod
    def _exhibit_event_name(exhibit: Exhibit) -> str:
        if exhibit.bailiff.tier == BailiffStatus.ADMITTED:
            return "exhibit_admitted"
        if exhibit.bailiff.tier in _OBJECTION_EVENT_TIERS:
            return "objection_strike"
        return "exhibit_admitted" if exhibit.is_admitted else "objection_strike"

    async def run_trial_stream(
        self,
        request: TrialRequest,
        replay_delay_s: float | None = None,
    ) -> AsyncGenerator[SSEEvent, None]:
        if request.cached_case_id and self.case_cache is not None and self.case_cache.has_case(request.cached_case_id):
            try:
                delay = replay_delay_s if replay_delay_s is not None else self.case_cache.replay_delay_s
                async for event in self.case_cache.replay_stream(
                    request.cached_case_id,
                    self.trial_store,
                    delay_s=delay,
                ):
                    yield event
            finally:
                await self.aclose()
            return

        trial_id = f"tr_{uuid.uuid4().hex[:10]}"
        started_at = time.perf_counter()
        meter_score = 50.0
        credibility = CredibilityLedger()

        try:
            effective_input, norm_note = normalize_claim_input(request.input_text, request.mode)

            # 1. Trial started
            yield SSEEvent(
                event="trial_started",
                trial_id=trial_id,
                data={
                    "trial_id": trial_id,
                    "mode": request.mode.value,
                    "input_text": effective_input,
                    "meter_score": meter_score,
                    "credibility": credibility.model_dump(mode="json"),
                },
            )

            if norm_note:
                yield SSEEvent(
                    event="phase_update",
                    trial_id=trial_id,
                    data={"phase": "discovery", "message": norm_note},
                )

            # 2. Discovery phase
            yield SSEEvent(
                event="phase_update",
                trial_id=trial_id,
                data={"phase": "discovery", "message": "Building Discovery Docket from primary sources..."},
            )
            if request.mode == TrialMode.CHATBOT_AUDIT:
                audit_urls = extract_urls_from_text(effective_input)
                search_query = distill_search_query(effective_input) or effective_input[:180]
                docket = await self._discovery.build_docket(search_query, extra_urls=audit_urls)
            else:
                docket = await self._discovery.build_docket(effective_input)

            source_summaries: list[SourceSummary] = [doc.to_summary() for doc in docket.values()]
            summaries = [s.model_dump(mode="json") for s in source_summaries]
            total_chars = sum(len(doc.cleaned_text) for doc in docket.values())
            yield SSEEvent(
                event="discovery_ready",
                trial_id=trial_id,
                data={"sources": summaries, "total_chars": total_chars},
            )

            ok_sources = [doc for doc in docket.values() if doc.fetch_status == "ok" and doc.cleaned_text]
            if not ok_sources:
                search_err = getattr(self._discovery, "last_search_error", None)
                if not docket:
                    if search_err:
                        reason = f"No sources retrieved — web search failed ({search_err})."
                    else:
                        reason = "No sources retrieved — web search returned 0 candidate URLs for this query."
                else:
                    counts = Counter(doc.fetch_status for doc in docket.values())
                    breakdown = ", ".join(f"{k}={v}" for k, v in counts.items())
                    reason = (
                        f"Retrieved {len(docket)} candidate URL(s), but all failed full-text extraction ({breakdown})."
                    )
                yield SSEEvent(
                    event="trial_error",
                    trial_id=trial_id,
                    data={
                        "code": "NO_SOURCES",
                        "message": reason,
                        "recoverable": True,
                    },
                )
                return

            # 3. Opening briefs
            yield SSEEvent(
                event="phase_update",
                trial_id=trial_id,
                data={"phase": "opening", "message": "Prosecution and Defence filing opening briefs..."},
            )
            pros_opening, def_opening = await self._lawyers.generate_opening_briefs(
                effective_input, docket, mode=request.mode
            )

            if not pros_opening.exhibits and not def_opening.exhibits:
                err_msg = _summarize_lawyer_failure(pros_opening.error, def_opening.error)
                logger.error("Trial %s aborted — 0 opening exhibits submitted: %s", trial_id, err_msg)
                yield SSEEvent(
                    event="trial_error",
                    trial_id=trial_id,
                    data={
                        "code": "LAWYER_LLM_FAILED",
                        "message": err_msg,
                        "recoverable": True,
                    },
                )
                return

            yield SSEEvent(
                event="brief_submitted",
                trial_id=trial_id,
                data={
                    "side": Side.prosecution.value,
                    "round": TrialRound.opening.value,
                    "thesis": pros_opening.thesis,
                    "exhibit_count": len(pros_opening.exhibits),
                },
            )
            yield SSEEvent(
                event="brief_submitted",
                trial_id=trial_id,
                data={
                    "side": Side.defence.value,
                    "round": TrialRound.opening.value,
                    "thesis": def_opening.thesis,
                    "exhibit_count": len(def_opening.exhibits),
                },
            )

            # 4. Bailiff verification — Opening round (IDs P-1..P-k, D-1..D-m interleaved)
            yield SSEEvent(
                event="phase_update",
                trial_id=trial_id,
                data={"phase": "bailiff", "round": TrialRound.opening.value, "message": "Bailiff auditing opening exhibits..."},
            )
            opening_pending: list[PendingExhibitItem] = []
            max_open = max(len(pros_opening.exhibits), len(def_opening.exhibits))
            for i in range(max_open):
                if i < len(pros_opening.exhibits):
                    opening_pending.append((f"P-{i + 1}", Side.prosecution, TrialRound.opening, pros_opening.exhibits[i]))
                if i < len(def_opening.exhibits):
                    opening_pending.append((f"D-{i + 1}", Side.defence, TrialRound.opening, def_opening.exhibits[i]))

            opening_verified = await self._bailiff.verify_exhibits(opening_pending, docket)
            all_exhibits: list[Exhibit] = list(opening_verified)

            for ex in opening_verified:
                meter_score, credibility = apply_exhibit_to_state(ex, meter_score, credibility)
                yield SSEEvent(
                    event=self._exhibit_event_name(ex),
                    trial_id=trial_id,
                    data={
                        "exhibit": ex.model_dump(mode="json"),
                        "meter_score": meter_score,
                        "credibility": credibility.model_dump(mode="json"),
                    },
                )

            # 5. Cross-Examination round
            yield SSEEvent(
                event="phase_update",
                trial_id=trial_id,
                data={"phase": "cross_exam", "message": "Counsels conducting cross-examination rebuttals..."},
            )
            pros_reb, def_reb = await self._lawyers.generate_cross_exam(
                effective_input, docket, opening_verified, credibility, mode=request.mode
            )

            cross_pending: list[PendingExhibitItem] = []
            if pros_reb is not None:
                yield SSEEvent(
                    event="brief_submitted",
                    trial_id=trial_id,
                    data={
                        "side": Side.prosecution.value,
                        "round": TrialRound.cross_exam.value,
                        "thesis": pros_reb.rebuttal_thesis,
                        "exhibit_count": 1,
                    },
                )
                cross_pending.append(("P-R1", Side.prosecution, TrialRound.cross_exam, pros_reb.exhibit))

            if def_reb is not None:
                yield SSEEvent(
                    event="brief_submitted",
                    trial_id=trial_id,
                    data={
                        "side": Side.defence.value,
                        "round": TrialRound.cross_exam.value,
                        "thesis": def_reb.rebuttal_thesis,
                        "exhibit_count": 1,
                    },
                )
                cross_pending.append(("D-R1", Side.defence, TrialRound.cross_exam, def_reb.exhibit))

            if cross_pending:
                yield SSEEvent(
                    event="phase_update",
                    trial_id=trial_id,
                    data={"phase": "bailiff", "round": TrialRound.cross_exam.value, "message": "Bailiff auditing cross-examination exhibits..."},
                )
                cross_verified = await self._bailiff.verify_exhibits(cross_pending, docket)
                all_exhibits.extend(cross_verified)
                for ex in cross_verified:
                    meter_score, credibility = apply_exhibit_to_state(ex, meter_score, credibility)
                    yield SSEEvent(
                        event=self._exhibit_event_name(ex),
                        trial_id=trial_id,
                        data={
                            "exhibit": ex.model_dump(mode="json"),
                            "meter_score": meter_score,
                            "credibility": credibility.model_dump(mode="json"),
                        },
                    )

            # 6. Blind 3-model jury deliberation
            ruling: JuryRuling | None = None
            if self.jury_service is None:
                yield SSEEvent(
                    event="phase_update",
                    trial_id=trial_id,
                    data={
                        "phase": "deliberation",
                        "message": "Trial evidence phase complete (Phase 3 Jury pending).",
                        "meter_score": meter_score,
                        "credibility": credibility.model_dump(mode="json"),
                    },
                )
            else:
                yield SSEEvent(
                    event="phase_update",
                    trial_id=trial_id,
                    data={
                        "phase": "deliberation",
                        "message": "Blind 3-model jury deliberating on surviving evidence...",
                    },
                )
                active_exhibits = [e for e in all_exhibits if e.is_admitted]
                async for item in self.jury_service.deliberate_stream(
                    effective_input, active_exhibits, credibility
                ):
                    if isinstance(item, JurorVote):
                        yield SSEEvent(
                            event="juror_voted",
                            trial_id=trial_id,
                            data={"vote": item.model_dump(mode="json")},
                        )
                    elif isinstance(item, JuryRuling):
                        ruling = item
                        meter_score = ruling.final_meter_score

            if self.trial_store is not None:
                self.trial_store.save(
                    StoredTrial(
                        trial_id=trial_id,
                        mode=request.mode,
                        input_text=effective_input,
                        sources=source_summaries,
                        exhibits=all_exhibits,
                        credibility=credibility,
                        ruling=ruling,
                        meter_score=meter_score,
                    )
                )

            if ruling is not None:
                yield SSEEvent(
                    event="verdict_reached",
                    trial_id=trial_id,
                    data={
                        "ruling": ruling.model_dump(mode="json"),
                        "credibility": credibility.model_dump(mode="json"),
                        "total_duration_ms": int((time.perf_counter() - started_at) * 1000),
                    },
                )

        except Exception as exc:  # noqa: BLE001 — never drop an open SSE stream without trial_error
            logger.exception("Unhandled error in trial stream %s", trial_id)
            yield SSEEvent(
                event="trial_error",
                trial_id=trial_id,
                data={
                    "code": "INTERNAL_ERROR",
                    "message": str(exc),
                    "recoverable": False,
                },
            )
        finally:
            await self.aclose()
