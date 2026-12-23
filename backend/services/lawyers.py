"""Adversarial courtroom counsel agents (Prosecution & Defence).

Courtroom role convention (strict):
- PROSECUTION (Side.prosecution): argues the claim / chatbot answer is FALSE,
  MISLEADING, or UNSUPPORTED by the primary evidence.
- DEFENCE (Side.defence): argues the claim / chatbot answer is TRUE, ACCURATE,
  or SUPPORTED by the primary evidence.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Optional, Sequence

from pydantic import BaseModel, Field, field_validator

from backend.config import MAX_LAWYER_PROMPT_SOURCES, ROLE_MODELS
from backend.models import (
    BailiffStatus,
    CredibilityLedger,
    Exhibit,
    RawExhibitSubmission,
    Side,
    SourceDocument,
    TrialMode,
)
from backend.services.discovery import format_docket_for_lawyer
from backend.services.llm_client import LLMClient

logger = logging.getLogger("perjury.lawyers")

_MAX_ARGUMENT_CHARS = 300

_PERJURY_STRIKE_TIERS = {
    BailiffStatus.PERJURY_FABRICATED,
    BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
    BailiffStatus.PERJURY_OVERREACH,
}


# ---------------------------------------------------------------------------
# Structured output schemas
# ---------------------------------------------------------------------------
class OpeningBriefOutput(BaseModel):
    thesis: str
    exhibits: list[RawExhibitSubmission] = Field(default_factory=list, max_length=3)
    error: Optional[str] = None


class _LLMOpeningBriefSchema(BaseModel):
    """Strict LLM-facing schema enforcing 2 to 3 exhibits during Opening."""

    thesis: str = Field(min_length=5, max_length=400)
    exhibits: list[RawExhibitSubmission] = Field(min_length=2, max_length=3)

    @field_validator("exhibits")
    @classmethod
    def _trim_arguments(cls, items: list[RawExhibitSubmission]) -> list[RawExhibitSubmission]:
        trimmed: list[RawExhibitSubmission] = []
        for item in items:
            arg = item.argument.strip()
            if len(arg) > _MAX_ARGUMENT_CHARS:
                arg = arg[: _MAX_ARGUMENT_CHARS - 1].rstrip() + "…"
            trimmed.append(
                RawExhibitSubmission(
                    argument=arg,
                    quote=item.quote.strip(),
                    source_id=item.source_id.strip().strip("[]"),
                )
            )
        return trimmed


class CrossExamOutput(BaseModel):
    rebuttal_thesis: str
    exhibit: RawExhibitSubmission

    @field_validator("exhibit")
    @classmethod
    def _normalize_exhibit(cls, item: RawExhibitSubmission) -> RawExhibitSubmission:
        arg = item.argument.strip()
        if len(arg) > _MAX_ARGUMENT_CHARS:
            arg = arg[: _MAX_ARGUMENT_CHARS - 1].rstrip() + "…"
        return RawExhibitSubmission(
            argument=arg,
            quote=item.quote.strip(),
            source_id=item.source_id.strip().strip("[]"),
        )


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------
def _subject_label(mode: TrialMode) -> str:
    return "chatbot response under audit" if mode == TrialMode.CHATBOT_AUDIT else "claim on trial"


_YES_NO_QUESTION_RE = re.compile(
    r"^(?:is|are|was|were|does|do|did|can|could|will|would|should|has|have)\b",
    re.IGNORECASE,
)


def _is_yes_no_question(claim: str) -> bool:
    stripped = (claim or "").strip()
    return bool(stripped) and (stripped.endswith("?") or bool(_YES_NO_QUESTION_RE.match(stripped)))


def _side_mandate(side: Side, mode: TrialMode, claim: str = "") -> tuple[str, str]:
    if mode == TrialMode.CHATBOT_AUDIT:
        if side == Side.prosecution:
            return (
                "PROSECUTION COUNSEL",
                (
                    "A raw AI chatbot response has been placed on the defence stand. "
                    "Your job is to AUDIT and INDICT the chatbot: check whether its factual claims and its own "
                    "`[chatbot_citation]` URLs actually support what it said, and expose hallucinations, "
                    "cherry-picking, missing qualifiers, overclaiming, or contradictions from independent `[web_search]` sources."
                ),
            )
        return (
            "DEFENCE COUNSEL",
            (
                "You represent the AI chatbot on the defence stand. "
                "Your job is to defend the factual accuracy of the chatbot's statements using strictly verified, "
                "verbatim quotes from the Discovery Docket (prioritizing `[chatbot_citation]` sources where valid, "
                "supplemented by corroborating `[web_search]` sources)."
            ),
        )

    subject = _subject_label(mode)
    question_clause_pros = (
        " If the input is phrased as a Yes/No question, you argue NO / FALSE."
        if _is_yes_no_question(claim)
        else ""
    )
    question_clause_def = (
        " If the input is phrased as a Yes/No question, you argue YES / TRUE."
        if _is_yes_no_question(claim)
        else ""
    )
    if side == Side.prosecution:
        return (
            "PROSECUTION COUNSEL",
            f"You MUST argue vigorously that the {subject} is FALSE, MISLEADING, OVERSTATED, or UNSUPPORTED by rigorous evidence.{question_clause_pros}",
        )
    return (
        "DEFENCE COUNSEL",
        f"You MUST argue vigorously that the {subject} is TRUE, ACCURATE, PLAUSIBLE, or SUPPORTED by the evidence.{question_clause_def}",
    )


def _audit_extra_rules(side: Side, mode: TrialMode) -> str:
    if mode != TrialMode.CHATBOT_AUDIT:
        return ""
    if side == Side.prosecution:
        return (
            "\n5. CHATBOT AUDIT FOCUS: Compare every concrete number, date, mechanism, and citation in the chatbot's "
            "response against both `[chatbot_citation]` and `[web_search]` sources. Call out any source misrepresentation."
        )
    return (
        "\n5. CHATBOT DEFENCE FOCUS: Ground your defence in what the `[chatbot_citation]` and `[web_search]` sources "
        "genuinely substantiate—NEVER invent or alter quotes to rescue a hallucinated detail, or the Bailiff will strike it."
    )


def _opening_system_prompt(side: Side, mode: TrialMode, valid_source_ids: Sequence[str], claim: str = "") -> str:
    title, mandate = _side_mandate(side, mode, claim=claim)
    ids_csv = ", ".join(valid_source_ids)
    extra = _audit_extra_rules(side, mode)
    return (
        f"You are {title} in an adversarial fact-checking courtroom.\n"
        f"{mandate}\n\n"
        "RULES OF EVIDENCE:\n"
        f"1. Cite ONLY valid source_id values from the Discovery Docket: [{ids_csv}].\n"
        "2. Submit 2 to 3 exhibits. Each exhibit MUST include a VERBATIM quote (15 to 45 words) "
        "copied character-for-character from the cited source text.\n"
        "3. Keep each exhibit's `argument` sharp, persuasive, courtroom-styled, and <= 300 characters.\n"
        "4. An automated Bailiff checks every quote against the full source text and penalizes "
        f"fabricated quotes, cherry-picked quotes that omit adjacent caveats, or overreaching claims.{extra}"
    )


def _cross_exam_system_prompt(side: Side, mode: TrialMode, valid_source_ids: Sequence[str], claim: str = "") -> str:
    title, mandate = _side_mandate(side, mode, claim=claim)
    ids_csv = ", ".join(valid_source_ids)
    extra = _audit_extra_rules(side, mode)
    return (
        f"You are {title} delivering a Cross-Examination rebuttal.\n"
        f"{mandate}\n\n"
        "CROSS-EXAMINATION RULES:\n"
        "1. Deliver a sharp `rebuttal_thesis` dismantling opposing counsel's strongest surviving exhibit "
        "(and capitalizing on any Bailiff perjury strikes against opposing counsel).\n"
        f"2. Submit STRICTLY 1 targeted rebuttal `exhibit` using ONLY a valid source_id from [{ids_csv}].\n"
        "3. Copy the `quote` VERBATIM (15 to 45 words) from the source text—do NOT reuse quotes already submitted in Opening.\n"
        f"4. Keep `argument` crisp, adversarial, and <= 300 characters.{extra}"
    )


def _summarize_opening_for_cross_exam(
    side: Side,
    opening_exhibits: Sequence[Exhibit],
    credibility: CredibilityLedger,
) -> str:
    opponent = Side.defence if side == Side.prosecution else Side.prosecution
    opp_score = credibility.defence if opponent == Side.defence else credibility.prosecution
    opp_strikes = credibility.defence_strikes if opponent == Side.defence else credibility.prosecution_strikes

    opp_admitted = [e for e in opening_exhibits if e.side == opponent and e.is_admitted]
    opp_perjury = [e for e in opening_exhibits if e.side == opponent and e.bailiff.tier in _PERJURY_STRIKE_TIERS]
    used_quotes = [e.quote for e in opening_exhibits]

    lines = [f"OPPOSING COUNSEL ({opponent.value.upper()}) CREDIBILITY: {opp_score}/100 ({opp_strikes} Bailiff strikes)"]

    if opp_admitted:
        lines.append("\nSURVIVING OPPONENT EXHIBITS TO COUNTER-ATTACK:")
        for ex in opp_admitted:
            lines.append(
                f"- [{ex.exhibit_id}] (from {ex.source_id}, status={ex.bailiff.tier.value}): "
                f"Argument: {ex.argument} | Quote: \"{ex.quote}\""
            )
    else:
        lines.append("\nSURVIVING OPPONENT EXHIBITS: None survived Bailiff scrutiny!")

    if opp_perjury:
        lines.append("\nOPPONENT BAILIFF PERJURY STRIKES TO EXPLOIT:")
        for ex in opp_perjury:
            lines.append(
                f"- [{ex.exhibit_id}] STRUCK for {ex.bailiff.tier.value}: {ex.bailiff.rationale}"
            )

    if used_quotes:
        lines.append("\nQUOTES ALREADY USED IN OPENING (do NOT repeat verbatim):")
        for q in used_quotes[:6]:
            lines.append(f"- \"{q[:140]}\"")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class LawyerService:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client or LLMClient()
        self._owns_llm = llm_client is None

    async def aclose(self) -> None:
        if self._owns_llm:
            await self._llm.aclose()

    async def __aenter__(self) -> "LawyerService":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    @staticmethod
    def _admissible_source_ids(docket: dict[str, SourceDocument]) -> list[str]:
        ok_ids = [sid for sid, doc in docket.items() if doc.fetch_status == "ok" and doc.cleaned_text]
        return ok_ids[:MAX_LAWYER_PROMPT_SOURCES]

    def _role_for_side(self, side: Side) -> str:
        desired = "prosecution_lawyer" if side == Side.prosecution else "defence_lawyer"
        configured = getattr(self._llm, "_role_models", ROLE_MODELS)
        if isinstance(configured, dict) and desired not in configured:
            return "lawyer"
        return desired

    async def _one_opening(
        self,
        side: Side,
        claim: str,
        docket_text: str,
        valid_ids: Sequence[str],
        mode: TrialMode,
    ) -> OpeningBriefOutput:
        if not valid_ids:
            return OpeningBriefOutput(thesis="No admissible sources available in docket.", exhibits=[])
        sys_prompt = _opening_system_prompt(side, mode, valid_ids, claim=claim)
        header = (
            "CHATBOT RESPONSE ON THE DEFENCE STAND (chatbot_audit):"
            if mode == TrialMode.CHATBOT_AUDIT
            else f"STATEMENT ON TRIAL ({mode.value}):"
        )
        user_prompt = (
            f"{header}\n{claim}\n\n"
            f"DISCOVERY DOCKET:\n{docket_text}\n\n"
            "File your Opening Brief JSON now."
        )
        role_name = self._role_for_side(side)
        try:
            res = await self._llm.call_json(
                role=role_name,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                schema=_LLMOpeningBriefSchema,
                temperature=0.25,
                max_tokens=900,
            )
            return OpeningBriefOutput(thesis=res.parsed.thesis.strip(), exhibits=res.parsed.exhibits)
        except Exception as exc:  # noqa: BLE001 — degrade gracefully if one counsel fails
            logger.error("%s opening brief failed: %s", side.value.capitalize(), exc)
            return OpeningBriefOutput(
                thesis=f"{side.value.capitalize()} counsel could not file an opening brief due to upstream error.",
                exhibits=[],
                error=str(exc),
            )

    async def generate_opening_briefs(
        self,
        claim: str,
        docket: dict[str, SourceDocument],
        mode: TrialMode = TrialMode.claim,
    ) -> tuple[OpeningBriefOutput, OpeningBriefOutput]:
        valid_ids = self._admissible_source_ids(docket)
        docket_text = format_docket_for_lawyer(docket)
        prosecution_brief, defence_brief = await asyncio.gather(
            self._one_opening(Side.prosecution, claim, docket_text, valid_ids, mode),
            self._one_opening(Side.defence, claim, docket_text, valid_ids, mode),
        )
        return prosecution_brief, defence_brief

    async def _one_cross_exam(
        self,
        side: Side,
        claim: str,
        docket_text: str,
        valid_ids: Sequence[str],
        opening_exhibits: Sequence[Exhibit],
        credibility: CredibilityLedger,
        mode: TrialMode,
    ) -> CrossExamOutput | None:
        if not valid_ids:
            return None
        sys_prompt = _cross_exam_system_prompt(side, mode, valid_ids, claim=claim)
        context_block = _summarize_opening_for_cross_exam(side, opening_exhibits, credibility)
        header = (
            "CHATBOT RESPONSE ON THE DEFENCE STAND (chatbot_audit):"
            if mode == TrialMode.CHATBOT_AUDIT
            else f"STATEMENT ON TRIAL ({mode.value}):"
        )
        user_prompt = (
            f"{header}\n{claim}\n\n"
            f"{context_block}\n\n"
            f"DISCOVERY DOCKET:\n{docket_text}\n\n"
            "File your Cross-Examination Rebuttal JSON now (strictly 1 exhibit)."
        )
        role_name = self._role_for_side(side)
        try:
            res = await self._llm.call_json(
                role=role_name,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                schema=CrossExamOutput,
                temperature=0.25,
                max_tokens=900,
            )
            return res.parsed
        except Exception as exc:  # noqa: BLE001 — degrade gracefully
            logger.error("%s cross-examination generation failed: %s", side.value.capitalize(), exc)
            return None

    async def generate_cross_exam(
        self,
        claim: str,
        docket: dict[str, SourceDocument],
        opening_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        mode: TrialMode = TrialMode.claim,
    ) -> tuple[CrossExamOutput | None, CrossExamOutput | None]:
        valid_ids = self._admissible_source_ids(docket)
        docket_text = format_docket_for_lawyer(docket)
        prosecution_reb, defence_reb = await asyncio.gather(
            self._one_cross_exam(Side.prosecution, claim, docket_text, valid_ids, opening_exhibits, credibility, mode),
            self._one_cross_exam(Side.defence, claim, docket_text, valid_ids, opening_exhibits, credibility, mode),
        )
        return prosecution_reb, defence_reb
