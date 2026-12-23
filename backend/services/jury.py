"""Blind 3-Model Jury (GPT-OSS / Qwen / Gemma) with deterministic consensus math.

Blindness: jurors only ever see the claim, the *active* exhibits (admitted,
contested-overreach, or hypothetically reinstated) and the credibility ledger.
Struck exhibits and lawyer theses are never shown.

Contract note: individual juror votes use ``VerdictLabel`` (SUPPORTED /
REFUTED / UNVERIFIABLE), while ``JuryRuling.final_verdict`` is ``FinalVerdict``
(``VerdictLabel | Literal["HUNG_JURY"]``) so Rule A sets
``consensus=JuryConsensus.HUNG_JURY`` and ``final_verdict="HUNG_JURY"``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from typing import Any, AsyncGenerator, Sequence, Union

from pydantic import BaseModel, Field, field_validator

from backend.config import ROLE_MODELS
from backend.models import (
    BailiffStatus,
    CredibilityLedger,
    Exhibit,
    JuryConsensus,
    JurorVote,
    JuryRuling,
    VerdictLabel,
)
from backend.services.llm_client import LLMClient

logger = logging.getLogger("perjury.jury")

JURY_SEATS: tuple[tuple[str, str], ...] = (
    ("juror_1", "juror_1"),
    ("juror_2", "juror_2"),
    ("juror_3", "juror_3"),
)
HUNG_CONFIDENCE_THRESHOLD = 0.60
NO_EXHIBITS_SUMMARY = "No admitted exhibits remain on the record to support a ruling."
_MAX_REASONING_CHARS = 280


# ---------------------------------------------------------------------------
# LLM-facing schema
# ---------------------------------------------------------------------------
class RawJurorOutput(BaseModel):
    verdict: VerdictLabel
    confidence: float = Field(..., ge=0.0, le=1.0)
    decisive_exhibit_ids: list[str] = Field(default_factory=list)
    one_line_reasoning: str = Field(..., max_length=_MAX_REASONING_CHARS)

    @field_validator("verdict", mode="before")
    @classmethod
    def _upper_verdict(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("confidence", mode="before")
    @classmethod
    def _percent_to_unit(cls, v: Any) -> Any:
        # Models sometimes answer 85 instead of 0.85.
        if isinstance(v, (int, float)) and 1.0 < float(v) <= 100.0:
            return float(v) / 100.0
        return v

    @field_validator("one_line_reasoning", mode="before")
    @classmethod
    def _truncate_reasoning(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = " ".join(v.split())
            if len(v) > _MAX_REASONING_CHARS:
                return v[: _MAX_REASONING_CHARS - 1].rstrip() + "…"
        return v


# ---------------------------------------------------------------------------
# Pure aggregation
# ---------------------------------------------------------------------------
def _vote_meter(vote: JurorVote) -> float:
    if vote.verdict == VerdictLabel.SUPPORTED:
        return 50.0 + 50.0 * vote.confidence
    if vote.verdict == VerdictLabel.REFUTED:
        return 50.0 - 50.0 * vote.confidence
    return 50.0


def _hung_summary(votes: Sequence[JurorVote], reason: str) -> str:
    parts = []
    for v in votes:
        reasoning = v.one_line_reasoning.strip().rstrip(".")
        if len(reasoning) > 110:
            reasoning = reasoning[:109].rstrip() + "…"
        parts.append(f"{v.juror_id} ({v.verdict.value}, {v.confidence:.2f}): {reasoning}")
    return f"{reason} — " + "; ".join(parts) + "."


def hung_jury_no_exhibits() -> JuryRuling:
    return JuryRuling(
        consensus=JuryConsensus.HUNG_JURY,
        final_verdict="HUNG_JURY",
        avg_confidence=0.0,
        final_meter_score=50.0,
        votes=[],
        dissenting_vote=None,
        contradiction_summary=NO_EXHIBITS_SUMMARY,
    )


def aggregate_jury_votes(votes: list[JurorVote]) -> JuryRuling:
    if not votes:
        return hung_jury_no_exhibits()

    avg_confidence = round(sum(v.confidence for v in votes) / len(votes), 3)
    meter = sum(_vote_meter(v) for v in votes) / len(votes)
    final_meter = round(min(100.0, max(0.0, meter)), 1)

    counts = Counter(v.verdict for v in votes)
    majority_verdict, top_count = counts.most_common(1)[0]

    hung_reason: str | None = None
    if top_count < 2:
        labels = " / ".join(v.verdict.value for v in votes)
        hung_reason = f"Hung jury: the panel split with no majority ({labels})"
    elif majority_verdict == VerdictLabel.UNVERIFIABLE:
        hung_reason = f"Hung jury: {top_count} of {len(votes)} jurors found the record UNVERIFIABLE"
    elif avg_confidence < HUNG_CONFIDENCE_THRESHOLD:
        hung_reason = (
            f"Hung jury: average confidence {avg_confidence:.2f} fell below the "
            f"{HUNG_CONFIDENCE_THRESHOLD:.2f} threshold despite a {majority_verdict.value} lean"
        )

    if hung_reason is not None:
        return JuryRuling(
            consensus=JuryConsensus.HUNG_JURY,
            final_verdict="HUNG_JURY",
            avg_confidence=avg_confidence,
            final_meter_score=final_meter,
            votes=list(votes),
            dissenting_vote=None,
            contradiction_summary=_hung_summary(votes, hung_reason),
        )

    if top_count == len(votes):
        return JuryRuling(
            consensus=JuryConsensus.UNANIMOUS,
            final_verdict=majority_verdict,
            avg_confidence=avg_confidence,
            final_meter_score=final_meter,
            votes=list(votes),
            dissenting_vote=None,
        )

    dissenter = next(v for v in votes if v.verdict != majority_verdict)
    return JuryRuling(
        consensus=JuryConsensus.SPLIT,
        final_verdict=majority_verdict,
        avg_confidence=avg_confidence,
        final_meter_score=final_meter,
        votes=list(votes),
        dissenting_vote=dissenter,
    )


# ---------------------------------------------------------------------------
# Prompting
# ---------------------------------------------------------------------------
_JUROR_SYSTEM_PROMPT = """You are an impartial juror in an adversarial fact-checking courtroom.
Decide whether the STATEMENT ON TRIAL is SUPPORTED, REFUTED, or UNVERIFIABLE using ONLY the exhibits on the record.

Guidance:
- PROSECUTION exhibits argue the statement is false/misleading; DEFENCE exhibits argue it is true.
- Every exhibit quote was verified verbatim against its source by the Bailiff.
- Exhibits marked "CONTESTED (Overreach penalty)" have a real quote but an overstated argument: weigh the quote, discount the spin.
- Weigh each side's credibility score and perjury strikes: a side caught fabricating or cherry-picking deserves less benefit of the doubt.
- Judge the statement's exact wording (e.g. specific numbers, causal language). Partial support for a weaker version is not full support.
- Choose UNVERIFIABLE when the record is genuinely insufficient or balanced.

Output: verdict, confidence (0.0-1.0), decisive_exhibit_ids (IDs from the record only), and one_line_reasoning (<= 280 chars)."""


def _status_note(ex: Exhibit, reinstated_ids: set[str]) -> str:
    if ex.exhibit_id in reinstated_ids:
        return "HYPOTHETICALLY REINSTATED (counterfactual: assume the Bailiff did not catch this)"
    if ex.bailiff.tier == BailiffStatus.PERJURY_OVERREACH:
        return "CONTESTED (Overreach penalty)"
    return ex.bailiff.tier.value


def visible_exhibits(active_exhibits: Sequence[Exhibit], reinstated_ids: set[str] | None = None) -> list[Exhibit]:
    """Defensive blindness filter: only admitted or explicitly reinstated exhibits."""
    reinstated = reinstated_ids or set()
    return [e for e in active_exhibits if e.is_admitted or e.exhibit_id in reinstated]


def build_juror_user_prompt(
    claim: str,
    exhibits: Sequence[Exhibit],
    credibility: CredibilityLedger,
    reinstated_ids: set[str] | None = None,
) -> str:
    reinstated = reinstated_ids or set()
    record = [
        {
            "exhibit_id": e.exhibit_id,
            "side": e.side.value,
            "round": e.round.value,
            "argument": e.argument,
            "quote": e.quote,
            "source_title": e.source_title or e.source_id,
            "status": _status_note(e, reinstated),
        }
        for e in exhibits
    ]
    ledger = {
        "prosecution": {"credibility": credibility.prosecution, "perjury_strikes": credibility.prosecution_strikes},
        "defence": {"credibility": credibility.defence, "perjury_strikes": credibility.defence_strikes},
    }
    return (
        f"STATEMENT ON TRIAL:\n{claim}\n\n"
        f"EXHIBITS ON THE RECORD:\n{json.dumps(record, ensure_ascii=False, indent=2)}\n\n"
        f"CREDIBILITY LEDGER:\n{json.dumps(ledger)}\n\n"
        "Deliver your independent verdict JSON now."
    )


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class JuryService:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client or LLMClient()
        self._owns_llm = llm_client is None

    async def aclose(self) -> None:
        if self._owns_llm:
            await self._llm.aclose()

    @staticmethod
    def _primary_spec(role: str) -> tuple[str, str]:
        chain = ROLE_MODELS.get(role) or ()
        if chain:
            return chain[0].model_id, chain[0].model_family
        return "unavailable", "unavailable"

    async def _vote_single_juror(
        self,
        juror_id: str,
        role: str,
        claim: str,
        active_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        reinstated_ids: set[str] | None = None,
    ) -> JurorVote:
        exhibits = visible_exhibits(active_exhibits, reinstated_ids)
        valid_ids = {e.exhibit_id for e in exhibits}
        try:
            res = await self._llm.call_json(
                role=role,
                system_prompt=_JUROR_SYSTEM_PROMPT,
                user_prompt=build_juror_user_prompt(claim, exhibits, credibility, reinstated_ids),
                schema=RawJurorOutput,
                temperature=0.15,
                max_tokens=400,
            )
        except Exception as exc:  # noqa: BLE001 — one juror outage must never crash deliberation
            logger.warning("Juror %s unavailable: %s", juror_id, exc)
            model_id, family = self._primary_spec(role)
            return JurorVote(
                juror_id=juror_id,
                model_id=model_id,
                model_family=family,
                used_fallback=True,
                verdict=VerdictLabel.UNVERIFIABLE,
                confidence=0.0,
                decisive_exhibit_ids=[],
                one_line_reasoning="Juror unavailable due to provider error.",
            )

        parsed = res.parsed
        decisive: list[str] = []
        for raw_id in parsed.decisive_exhibit_ids:
            eid = str(raw_id).strip().strip("[]")
            if eid in valid_ids and eid not in decisive:
                decisive.append(eid)
        return JurorVote(
            juror_id=juror_id,
            model_id=res.model_id,
            model_family=res.model_family,
            used_fallback=res.used_fallback,
            verdict=parsed.verdict,
            confidence=round(float(parsed.confidence), 3),
            decisive_exhibit_ids=decisive,
            one_line_reasoning=parsed.one_line_reasoning,
        )

    async def deliberate_stream(
        self,
        claim: str,
        active_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        reinstated_ids: set[str] | None = None,
    ) -> AsyncGenerator[Union[JurorVote, JuryRuling], None]:
        if not visible_exhibits(active_exhibits, reinstated_ids):
            yield hung_jury_no_exhibits()
            return

        tasks = [
            asyncio.create_task(
                self._vote_single_juror(jid, role, claim, active_exhibits, credibility, reinstated_ids)
            )
            for jid, role in JURY_SEATS
        ]
        votes: list[JurorVote] = []
        try:
            for fut in asyncio.as_completed(tasks):
                vote = await fut
                votes.append(vote)
                yield vote
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()

        seat_order = {jid: i for i, (jid, _) in enumerate(JURY_SEATS)}
        votes.sort(key=lambda v: seat_order.get(v.juror_id, 99))
        yield aggregate_jury_votes(votes)

    async def deliberate(
        self,
        claim: str,
        active_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        reinstated_ids: set[str] | None = None,
    ) -> JuryRuling:
        if not visible_exhibits(active_exhibits, reinstated_ids):
            return hung_jury_no_exhibits()
        votes = await asyncio.gather(
            *(
                self._vote_single_juror(jid, role, claim, active_exhibits, credibility, reinstated_ids)
                for jid, role in JURY_SEATS
            )
        )
        return aggregate_jury_votes(list(votes))
