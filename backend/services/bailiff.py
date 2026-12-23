"""4-Tier Live Perjury Engine (BailiffService).

Tier pipeline per submitted exhibit:
- Tier 4 (INADMISSIBLE_UNREACHABLE): Source in docket has fetch_status in
  ("unreachable", "paywalled", "timeout") -> 0 penalty, 0.0 meter_delta, struck neutrally.
- Tier 1 (PERJURY_FABRICATED): Missing source_id/URL OR rapidfuzz partial_ratio
  < FUZZY_MATCH_THRESHOLD (82.0) -> -25 penalty, -15.0 meter_delta, struck.
- Tier 2 (PERJURY_CONTEXT_AMPUTATION): Quote matches source, but batched LLM audit
  of ±500-char window finds omitted qualifying/contradicting text -> -20 penalty,
  -12.0 meter_delta, struck with red-diff ContextDiff offsets.
- Tier 3 (PERJURY_OVERREACH): Quote & context consistent, but argument extrapolates
  beyond text (e.g. correlation -> causation) -> -10 penalty, -10.0 meter_delta,
  remains admitted (contested/downgraded).
- ADMITTED: Verified quote & faithful framing -> 0 penalty,
  meter_delta = round(8.0 + 4.0 * verification_strength, 2) (+8.0..+12.0).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Literal, Sequence

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from backend.config import (
    CONTEXT_WINDOW_RADIUS,
    FUZZY_MATCH_THRESHOLD,
    PENALTY_CONTEXT_AMPUTATION,
    PENALTY_FABRICATED,
    PENALTY_OVERREACH,
    PENALTY_UNREACHABLE,
)
from backend.models import (
    BailiffStatus,
    BailiffVerdict,
    ContextDiff,
    Exhibit,
    RawExhibitSubmission,
    Side,
    SourceDocument,
    TrialRound,
)
from backend.services.llm_client import LLMClient

logger = logging.getLogger("perjury.bailiff")

_MIN_QUOTE_CHARS = 10
_OMITTED_FUZZY_THRESHOLD = 75.0
_UNREACHABLE_STATUSES = {"unreachable", "paywalled", "timeout"}

_CHAR_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u00ab": '"',
        "\u00bb": '"',
        "\u2033": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u2009": " ",
        "\u202f": " ",
    }
)

PendingExhibitItem = tuple[str, Side, TrialRound, RawExhibitSubmission]


# ---------------------------------------------------------------------------
# Deterministic text matching & ±500-char slicer
# ---------------------------------------------------------------------------
def _safe_char_lower(ch: str) -> str:
    """Lowercase a single character without changing string length (e.g. 'İ')."""
    low = ch.lower()
    return low if len(low) == 1 else ch


def _normalize_with_index_map(text: str) -> tuple[str, list[int]]:
    """Normalize quotes/dashes/whitespace/case while mapping each char back to ``text``."""
    if not text:
        return "", []
    translated = text.translate(_CHAR_TRANSLATION)
    chars: list[str] = []
    idx_map: list[int] = []
    for orig_idx, ch in enumerate(translated):
        if ch.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                idx_map.append(orig_idx)
        else:
            chars.append(_safe_char_lower(ch))
            idx_map.append(orig_idx)
    if chars and chars[-1] == " ":
        chars.pop()
        idx_map.pop()
    return "".join(chars), idx_map


def normalize_for_match(text: str) -> str:
    """Normalize smart punctuation, whitespace, and case with 1-to-1 char safety."""
    norm, _ = _normalize_with_index_map(text)
    return norm


def locate_quote_in_source(quote: str, source_text: str) -> tuple[float, int, int]:
    """Return ``(fuzzy_score, start_idx, end_idx)`` in ``source_text``."""
    if not quote or not source_text:
        return 0.0, 0, 0
    norm_quote = normalize_for_match(quote)
    if len(norm_quote) < _MIN_QUOTE_CHARS:
        return 0.0, 0, 0

    norm_source, idx_map = _normalize_with_index_map(source_text)
    if not norm_source:
        return 0.0, 0, 0

    alignment = fuzz.partial_ratio_alignment(norm_quote, norm_source)
    if alignment is None or alignment.dest_end <= alignment.dest_start:
        return 0.0, 0, 0

    score = float(alignment.score)
    # Guard against partial_ratio sliding a tiny source across a longer fabricated quote.
    if len(norm_quote) > len(norm_source):
        score = min(score, float(fuzz.ratio(norm_quote, norm_source)))

    n_src = len(source_text)
    dest_start = max(0, min(alignment.dest_start, len(idx_map) - 1))
    dest_end = max(dest_start + 1, min(alignment.dest_end, len(idx_map)))

    start_idx = max(0, min(idx_map[dest_start], n_src))
    end_idx = max(start_idx, min(idx_map[dest_end - 1] + 1, n_src))
    return round(score, 2), start_idx, end_idx


def slice_context_window(
    source_text: str,
    match_start: int,
    match_end: int,
    radius: int = CONTEXT_WINDOW_RADIUS,
) -> tuple[str, int, int]:
    """Slice ``±radius`` chars around ``[match_start, match_end]`` in ``source_text``."""
    n = len(source_text)
    clamped_start = max(0, min(match_start, n))
    clamped_end = max(clamped_start, min(match_end, n))
    win_start = max(0, clamped_start - radius)
    win_end = min(n, clamped_end + radius)
    window_text = source_text[win_start:win_end]
    quote_start_in_window = clamped_start - win_start
    quote_end_in_window = clamped_end - win_start
    return window_text, quote_start_in_window, quote_end_in_window


def _length_preserving_lower(text: str) -> str:
    return "".join(_safe_char_lower(c) for c in text.translate(_CHAR_TRANSLATION))


def find_omitted_span(window_text: str, omitted_sentence: str) -> tuple[int | None, int | None]:
    """Locate ``omitted_sentence`` within ``window_text`` for red-diff highlighting."""
    if not window_text or not omitted_sentence:
        return None, None
    needle_raw = omitted_sentence.strip()
    if len(needle_raw) < 4:
        return None, None

    # 1. Fast exact case-insensitive substring match (length-preserving).
    hay_low = _length_preserving_lower(window_text)
    ndl_low = _length_preserving_lower(needle_raw)
    pos = hay_low.find(ndl_low)
    if pos != -1:
        end = min(len(window_text), pos + len(ndl_low))
        return pos, end

    # 2. Fuzzy fallback for whitespace/newline/punctuation drift.
    norm_needle = normalize_for_match(needle_raw)
    if len(norm_needle) < 4:
        return None, None
    norm_window, idx_map = _normalize_with_index_map(window_text)
    if not norm_window:
        return None, None

    alignment = fuzz.partial_ratio_alignment(norm_needle, norm_window)
    if alignment is None or alignment.dest_end <= alignment.dest_start:
        return None, None

    score = float(alignment.score)
    if len(norm_needle) > len(norm_window):
        score = min(score, float(fuzz.ratio(norm_needle, norm_window)))
    if score < _OMITTED_FUZZY_THRESHOLD:
        return None, None

    dest_start = max(0, min(alignment.dest_start, len(idx_map) - 1))
    dest_end = max(dest_start + 1, min(alignment.dest_end, len(idx_map)))
    start_idx = max(0, min(idx_map[dest_start], len(window_text)))
    end_idx = max(start_idx, min(idx_map[dest_end - 1] + 1, len(window_text)))
    return start_idx, end_idx


# ---------------------------------------------------------------------------
# Batched LLM schema & internal candidate carrier
# ---------------------------------------------------------------------------
class BailiffItemAssessment(BaseModel):
    exhibit_id: str
    verdict: Literal["ADMITTED", "PERJURY_CONTEXT_AMPUTATION", "PERJURY_OVERREACH"]
    verification_strength: float = Field(default=0.7, ge=0.0, le=1.0)
    rationale: str
    omitted_sentence: str | None = None
    contradiction_reason: str | None = None


class BailiffBatchOutput(BaseModel):
    assessments: list[BailiffItemAssessment] = Field(default_factory=list)


@dataclass
class _QueuedCandidate:
    order_idx: int
    exhibit_id: str
    side: Side
    round: TrialRound
    submission: RawExhibitSubmission
    source_doc: SourceDocument
    fuzzy_score: float
    window_text: str
    quote_start: int
    quote_end: int


_BAILIFF_SYSTEM_PROMPT = """You are the Courtroom Bailiff & Forensic Evidence Auditor.
Every exhibit below ALREADY passed verbatim quote verification against its cited source.
Your sole duty is to audit each exhibit's `argument` and `quote` against the surrounding ±500-character `window_text` from the source.

Classify each exhibit into EXACTLY ONE verdict:
1. "PERJURY_CONTEXT_AMPUTATION":
   Flag ONLY when text inside `window_text` OUTSIDE the lawyer's `quote` contains explicit qualifiers, negations, sample-size/animal-only caveats, dates, conditional clauses, or study limitations that materially weaken, reverse, or contradict the lawyer's framing.
   - When flagging this, `omitted_sentence` MUST be copied VERBATIM character-for-character from `window_text`, and `contradiction_reason` must briefly state how that omitted sentence undermines the lawyer's argument.
2. "PERJURY_OVERREACH":
   Flag when the quote and surrounding `window_text` are consistent (no contradicting caveat was cut out), BUT the lawyer's `argument` extrapolates beyond what the text entails (e.g., claiming observational correlation proves causation, universalizing a narrow population, or inflating tentative findings into certainty).
3. "ADMITTED":
   Return when the quote accurately reflects its surrounding context and the lawyer's `argument` is a fair, textually grounded inference. Assign `verification_strength` between 0.5 and 1.0 based on how directly and strongly the quote supports the argument.

Return an assessment for EVERY `exhibit_id` submitted."""


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class BailiffService:
    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client or LLMClient()
        self._owns_llm = llm_client is None

    async def aclose(self) -> None:
        if self._owns_llm:
            await self._llm.aclose()

    async def __aenter__(self) -> "BailiffService":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    @staticmethod
    def _resolve_source(
        raw_source_id: str,
        docket: dict[str, SourceDocument],
    ) -> SourceDocument | None:
        key = raw_source_id.strip().strip("[]")
        if key in docket:
            return docket[key]
        upper_key = key.upper()
        if upper_key in docket:
            return docket[upper_key]
        for doc in docket.values():
            if doc.url.strip() == key:
                return doc
        return None

    def _build_from_assessment(
        self,
        cand: _QueuedCandidate,
        assessment: BailiffItemAssessment | None,
    ) -> Exhibit:
        if assessment is None:
            assessment = BailiffItemAssessment(
                exhibit_id=cand.exhibit_id,
                verdict="ADMITTED",
                verification_strength=0.6,
                rationale="Quote verified verbatim in source document.",
            )

        strength = max(0.0, min(1.0, float(assessment.verification_strength)))
        rationale = assessment.rationale.strip() or "Evaluated by courtroom Bailiff."

        if assessment.verdict == "PERJURY_CONTEXT_AMPUTATION":
            omitted_raw = (assessment.omitted_sentence or "").strip()
            omitted_start, omitted_end = (
                find_omitted_span(cand.window_text, omitted_raw) if omitted_raw else (None, None)
            )
            diff = ContextDiff(
                window_text=cand.window_text,
                quote_start=cand.quote_start,
                quote_end=cand.quote_end,
                omitted_sentence=omitted_raw or "(Surrounding context qualifies or contradicts quote)",
                omitted_start=omitted_start,
                omitted_end=omitted_end,
                contradiction_reason=(assessment.contradiction_reason or rationale).strip(),
            )
            verdict = BailiffVerdict(
                tier=BailiffStatus.PERJURY_CONTEXT_AMPUTATION,
                fuzzy_match_score=cand.fuzzy_score,
                credibility_penalty=PENALTY_CONTEXT_AMPUTATION,
                meter_delta=-12.0,
                verification_strength=strength,
                rationale=rationale,
                context_diff=diff,
            )
            is_admitted, is_struck = False, True

        elif assessment.verdict == "PERJURY_OVERREACH":
            verdict = BailiffVerdict(
                tier=BailiffStatus.PERJURY_OVERREACH,
                fuzzy_match_score=cand.fuzzy_score,
                credibility_penalty=PENALTY_OVERREACH,
                meter_delta=-10.0,
                verification_strength=strength,
                rationale=rationale,
                context_diff=None,
            )
            is_admitted, is_struck = True, False

        else:
            meter_delta = round(8.0 + 4.0 * strength, 2)
            verdict = BailiffVerdict(
                tier=BailiffStatus.ADMITTED,
                fuzzy_match_score=cand.fuzzy_score,
                credibility_penalty=0,
                meter_delta=meter_delta,
                verification_strength=strength,
                rationale=rationale,
                context_diff=None,
            )
            is_admitted, is_struck = True, False

        return Exhibit(
            exhibit_id=cand.exhibit_id,
            side=cand.side,
            round=cand.round,
            argument=cand.submission.argument,
            quote=cand.submission.quote,
            source_id=cand.source_doc.source_id,
            source_url=cand.source_doc.url,
            source_title=cand.source_doc.title,
            bailiff=verdict,
            is_admitted=is_admitted,
            is_struck=is_struck,
        )

    async def verify_exhibits(
        self,
        submissions: Sequence[PendingExhibitItem],
        docket: dict[str, SourceDocument],
    ) -> list[Exhibit]:
        if not submissions:
            return []

        results: list[Exhibit | None] = [None] * len(submissions)
        queued: list[_QueuedCandidate] = []

        # Step A — Deterministic pre-check (<10ms across all exhibits)
        for idx, (exhibit_id, side, trial_round, sub) in enumerate(submissions):
            source_doc = self._resolve_source(sub.source_id, docket)

            # Tier 4 FIRST: source exists in docket, but was unreachable / paywalled / timed out
            if source_doc is not None and source_doc.fetch_status in _UNREACHABLE_STATUSES:
                results[idx] = Exhibit(
                    exhibit_id=exhibit_id,
                    side=side,
                    round=trial_round,
                    argument=sub.argument,
                    quote=sub.quote,
                    source_id=source_doc.source_id,
                    source_url=source_doc.url,
                    source_title=source_doc.title,
                    bailiff=BailiffVerdict(
                        tier=BailiffStatus.INADMISSIBLE_UNREACHABLE,
                        fuzzy_match_score=0.0,
                        credibility_penalty=PENALTY_UNREACHABLE,
                        meter_delta=0.0,
                        verification_strength=0.0,
                        rationale=(
                            f"Source {source_doc.source_id} ({source_doc.domain}) was {source_doc.fetch_status}; "
                            "exhibit excluded neutrally without credibility penalty."
                        ),
                    ),
                    is_admitted=False,
                    is_struck=True,
                )
                continue

            # Tier 1a: Invented source_id / URL not in docket
            if source_doc is None:
                results[idx] = Exhibit(
                    exhibit_id=exhibit_id,
                    side=side,
                    round=trial_round,
                    argument=sub.argument,
                    quote=sub.quote,
                    source_id=sub.source_id,
                    source_url=None,
                    source_title=None,
                    bailiff=BailiffVerdict(
                        tier=BailiffStatus.PERJURY_FABRICATED,
                        fuzzy_match_score=0.0,
                        credibility_penalty=PENALTY_FABRICATED,
                        meter_delta=-15.0,
                        verification_strength=0.0,
                        rationale=f"Cited source {sub.source_id!r} does not exist in the Discovery Docket.",
                    ),
                    is_admitted=False,
                    is_struck=True,
                )
                continue

            # Tier 1b: Fuzzy match against source_doc.cleaned_text
            score, match_start, match_end = locate_quote_in_source(sub.quote, source_doc.cleaned_text)
            if score < FUZZY_MATCH_THRESHOLD:
                results[idx] = Exhibit(
                    exhibit_id=exhibit_id,
                    side=side,
                    round=trial_round,
                    argument=sub.argument,
                    quote=sub.quote,
                    source_id=source_doc.source_id,
                    source_url=source_doc.url,
                    source_title=source_doc.title,
                    bailiff=BailiffVerdict(
                        tier=BailiffStatus.PERJURY_FABRICATED,
                        fuzzy_match_score=score,
                        credibility_penalty=PENALTY_FABRICATED,
                        meter_delta=-15.0,
                        verification_strength=0.0,
                        rationale=(
                            f"Quote could not be verified verbatim in {source_doc.source_id} "
                            f"(fuzzy match {score:.1f}% < {FUZZY_MATCH_THRESHOLD:.0f}% threshold)."
                        ),
                    ),
                    is_admitted=False,
                    is_struck=True,
                )
                continue

            # Passed deterministic check -> slice ±500-char context window for Step B
            window_text, quote_start, quote_end = slice_context_window(
                source_doc.cleaned_text, match_start, match_end, radius=CONTEXT_WINDOW_RADIUS
            )
            queued.append(
                _QueuedCandidate(
                    order_idx=idx,
                    exhibit_id=exhibit_id,
                    side=side,
                    round=trial_round,
                    submission=sub,
                    source_doc=source_doc,
                    fuzzy_score=score,
                    window_text=window_text,
                    quote_start=quote_start,
                    quote_end=quote_end,
                )
            )

        # Step B — Single batched LLM check for Context Amputation & Overreach
        if queued:
            batch_items = [
                {
                    "exhibit_id": c.exhibit_id,
                    "side": c.side.value,
                    "source_id": c.source_doc.source_id,
                    "source_title": c.source_doc.title,
                    "lawyer_argument": c.submission.argument,
                    "lawyer_quote": c.submission.quote,
                    "surrounding_window_text": c.window_text,
                }
                for c in queued
            ]
            user_prompt = (
                "Audit the following verified-quote exhibits in a single batch:\n"
                + json.dumps(batch_items, ensure_ascii=False, indent=2)
            )
            assessments_by_id: dict[str, BailiffItemAssessment] = {}
            try:
                llm_res = await self._llm.call_json(
                    role="bailiff",
                    system_prompt=_BAILIFF_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    schema=BailiffBatchOutput,
                    temperature=0.1,
                    max_tokens=1500,
                )
                assessments_by_id = {a.exhibit_id: a for a in llm_res.parsed.assessments}
            except Exception as exc:  # noqa: BLE001 — fallback to ADMITTED (0.6) if batch LLM fails
                logger.warning("Bailiff batched LLM check failed; defaulting verified quotes to ADMITTED: %s", exc)

            for cand in queued:
                results[cand.order_idx] = self._build_from_assessment(
                    cand, assessments_by_id.get(cand.exhibit_id)
                )

        return [ex for ex in results if ex is not None]
