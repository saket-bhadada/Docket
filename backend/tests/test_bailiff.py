"""Deterministic offline unit tests for the 4-Tier Bailiff Perjury Engine."""

from __future__ import annotations

from typing import Any

import pytest

from backend.config import Settings
from backend.models import (
    BailiffStatus,
    RawExhibitSubmission,
    Side,
    SourceDocument,
    TrialRound,
)
from backend.services.bailiff import (
    BailiffBatchOutput,
    BailiffItemAssessment,
    BailiffService,
    find_omitted_span,
    locate_quote_in_source,
    normalize_for_match,
    slice_context_window,
)
from backend.services.llm_client import LLMCallResult, LLMClient


def _offline_llm() -> LLMClient:
    return LLMClient(settings=Settings(_env_file=None, groq_api_key="test-groq"))


# ~2,150-char realistic biomedical article fixture with a clear caveat 120 chars after the headline quote.
_PREFIX_BG = (
    "Background: Polyphenol-rich botanical extracts have attracted widespread commercial interest over the past "
    "decade as putative metabolic enhancers. Preliminary cell-culture assays suggested mitochondrial uncoupling "
    "at supraphysiological concentrations, prompting preclinical rodent investigations across three laboratories. "
) * 3

_HEADLINE_QUOTE = (
    "daily supplementation with Compound-X reduced visceral adipose tissue mass by 42% over eight weeks"
)
_BRIDGE_120_CHARS = (
    " compared with vehicle-treated controls in the high-fat chow cohort (p = 0.004, n = 14 per group) at necropsy."
)
_OMITTED_CAVEAT = (
    "However, this effect was observed only in mice given 50x the human dose and has never been replicated in human clinical trials."
)
_SUFFIX_DISCUSSION = (
    " Furthermore, hepatotoxicity markers including serum ALT and AST rose three-fold in the high-dose murine arm, "
    "precluding direct dose translation to human subjects. Independent Phase I safety trials at tolerated human "
    "doses (15 mg/day) detected zero statistically significant change in body weight, metabolic rate, or lipid panels "
    "after twelve weeks of double-blind follow-up across 180 adult volunteers."
) * 2

REALISTIC_2K_SOURCE = f"{_PREFIX_BG}In our primary experiment, {_HEADLINE_QUOTE}{_BRIDGE_120_CHARS} {_OMITTED_CAVEAT}{_SUFFIX_DISCUSSION}"


def _sample_docket() -> dict[str, SourceDocument]:
    assert len(REALISTIC_2K_SOURCE) >= 2000
    return {
        "SRC-1": SourceDocument(
            source_id="SRC-1",
            url="https://journal.example.org/compound-x-study",
            title="Preclinical Evaluation of Compound-X in Murine Obesity",
            domain="journal.example.org",
            cleaned_text=REALISTIC_2K_SOURCE,
            fetch_status="ok",
        ),
        "SRC-2": SourceDocument(
            source_id="SRC-2",
            url="https://paywall.example.com/editorial",
            title="Restricted Editorial on Metabolic Supplements",
            domain="paywall.example.com",
            cleaned_text="",
            fetch_status="paywalled",
        ),
    }


# ---------------------------------------------------------------------------
# Pure deterministic text-matching & window-slicing helpers
# ---------------------------------------------------------------------------
def test_text_helpers_smart_quotes_tiny_guard_and_alignment() -> None:
    fancy = "  “Compound–X”   showed\n\n‘zero’\tchange  "
    assert normalize_for_match(fancy) == '"compound-x" showed \'zero\' change'

    # Tiny quote (< 10 chars) must return 0.0
    score_tiny, s_tiny, e_tiny = locate_quote_in_source("too short", REALISTIC_2K_SOURCE)
    assert score_tiny == 0.0 and (s_tiny, e_tiny) == (0, 0)

    # Multi-whitespace + smart-quote source alignment
    messy_src = "Intro line.\n\n   “Daily supplementation—with Compound-X”   worked in mice.   End."
    score, start, end = locate_quote_in_source(
        '"Daily supplementation-with Compound-X" worked in mice.', messy_src
    )
    assert score >= 95.0
    assert messy_src[start:end] == "“Daily supplementation—with Compound-X”   worked in mice."

    win, q_start, q_end = slice_context_window(messy_src, start, end, radius=10)
    assert win[q_start:q_end] == "“Daily supplementation—with Compound-X”   worked in mice."

    # Fuzzy omitted span fallback when punctuation/whitespace drifts slightly
    om_s, om_e = find_omitted_span(
        "Result held. However, this effect was observed\nonly in mice given 50x dose! Tail.",
        "However, this effect was observed only in mice given 50x dose.",
    )
    assert om_s is not None and om_e is not None


# ---------------------------------------------------------------------------
# 1. Tier 1 — PERJURY_FABRICATED
# ---------------------------------------------------------------------------
async def test_tier1_fabricated_missing_source_and_low_fuzzy(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()

    async def _must_not_call_llm(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("llm_client.call_json must NOT be invoked for Tier 1 deterministic failures")

    monkeypatch.setattr(llm, "call_json", _must_not_call_llm)
    bailiff = BailiffService(llm_client=llm)
    docket = _sample_docket()

    submissions = [
        (
            "D-1",
            Side.defence,
            TrialRound.opening,
            RawExhibitSubmission(
                argument="Secret clinical trial proved Compound-X works in humans.",
                quote=_HEADLINE_QUOTE,
                source_id="SRC-99",  # Invented source_id
            ),
        ),
        (
            "D-2",
            Side.defence,
            TrialRound.opening,
            RawExhibitSubmission(
                argument="FDA approved Compound-X for human weight loss in 2025.",
                quote="The FDA granted full over-the-counter approval for Compound-X after 10,000 human patients lost weight.",
                source_id="SRC-1",  # Real source, fabricated quote
            ),
        ),
    ]

    exhibits = await bailiff.verify_exhibits(submissions, docket)
    assert len(exhibits) == 2

    missing_src, bad_quote = exhibits[0], exhibits[1]
    assert missing_src.bailiff.tier == BailiffStatus.PERJURY_FABRICATED
    assert missing_src.bailiff.fuzzy_match_score == 0.0
    assert missing_src.bailiff.credibility_penalty == -25
    assert missing_src.bailiff.meter_delta == -15.0
    assert missing_src.is_admitted is False and missing_src.is_struck is True

    assert bad_quote.bailiff.tier == BailiffStatus.PERJURY_FABRICATED
    assert bad_quote.bailiff.fuzzy_match_score < 82.0
    assert bad_quote.bailiff.credibility_penalty == -25
    assert bad_quote.bailiff.meter_delta == -15.0
    assert bad_quote.is_admitted is False and bad_quote.is_struck is True


# ---------------------------------------------------------------------------
# 2. Tier 2 — PERJURY_CONTEXT_AMPUTATION + Red-Diff Offsets
# ---------------------------------------------------------------------------
async def test_tier2_context_amputation_window_and_red_diff_offsets(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()

    async def _mock_call_json(role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        assert role == "bailiff"
        assert _OMITTED_CAVEAT in user_prompt  # ±500-char window captured the caveat 120 chars later!
        parsed = BailiffBatchOutput(
            assessments=[
                BailiffItemAssessment(
                    exhibit_id="D-1",
                    verdict="PERJURY_CONTEXT_AMPUTATION",
                    verification_strength=0.2,
                    rationale="Counsel cherry-picked murine fat loss while omitting the immediate rodent-only 50x-dose caveat.",
                    omitted_sentence=_OMITTED_CAVEAT,
                    contradiction_reason="Effect occurred only in mice at 50x human dose and failed human replication.",
                )
            ]
        )
        return LLMCallResult(
            parsed=parsed,
            model_id="openai/gpt-oss-20b",
            model_family="OpenAI GPT-OSS",
            provider="groq",
            used_fallback=False,
            latency_ms=42,
        )

    monkeypatch.setattr(llm, "call_json", _mock_call_json)
    bailiff = BailiffService(llm_client=llm)

    exhibits = await bailiff.verify_exhibits(
        [
            (
                "D-1",
                Side.defence,
                TrialRound.opening,
                RawExhibitSubmission(
                    argument="Compound-X reliably cuts human visceral body fat by 42% in two months.",
                    quote=_HEADLINE_QUOTE,
                    source_id="SRC-1",
                ),
            )
        ],
        _sample_docket(),
    )
    assert len(exhibits) == 1
    ex = exhibits[0]

    assert ex.bailiff.tier == BailiffStatus.PERJURY_CONTEXT_AMPUTATION
    assert ex.bailiff.fuzzy_match_score >= 99.0
    assert ex.bailiff.credibility_penalty == -20
    assert ex.bailiff.meter_delta == -12.0
    assert ex.is_admitted is False and ex.is_struck is True

    diff = ex.bailiff.context_diff
    assert diff is not None
    assert diff.window_text[diff.quote_start : diff.quote_end] == _HEADLINE_QUOTE
    assert diff.omitted_start is not None and diff.omitted_end is not None
    assert diff.window_text[diff.omitted_start : diff.omitted_end] == _OMITTED_CAVEAT


# ---------------------------------------------------------------------------
# 3. Tier 3 — PERJURY_OVERREACH
# ---------------------------------------------------------------------------
async def test_tier3_overreach_contested_penalty(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()

    async def _mock_call_json(role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        parsed = BailiffBatchOutput(
            assessments=[
                BailiffItemAssessment(
                    exhibit_id="P-1",
                    verdict="PERJURY_OVERREACH",
                    verification_strength=0.45,
                    rationale="Source reports null 12-week Phase I results, which counsel extrapolates into proof of permanent toxicity in all humans.",
                )
            ]
        )
        return LLMCallResult(parsed, "openai/gpt-oss-20b", "OpenAI GPT-OSS", "groq", False, 30)

    monkeypatch.setattr(llm, "call_json", _mock_call_json)
    bailiff = BailiffService(llm_client=llm)

    quote = "detected zero statistically significant change in body weight, metabolic rate, or lipid panels after twelve weeks"
    exhibits = await bailiff.verify_exhibits(
        [
            (
                "P-1",
                Side.prosecution,
                TrialRound.opening,
                RawExhibitSubmission(
                    argument="Human trials prove Compound-X permanently damages human metabolism forever.",
                    quote=quote,
                    source_id="SRC-1",
                ),
            )
        ],
        _sample_docket(),
    )
    ex = exhibits[0]
    assert ex.bailiff.tier == BailiffStatus.PERJURY_OVERREACH
    assert ex.bailiff.credibility_penalty == -10
    assert ex.bailiff.meter_delta == -10.0
    assert ex.is_admitted is True
    assert ex.is_struck is False
    assert ex.bailiff.context_diff is None


# ---------------------------------------------------------------------------
# 4. Tier 4 — INADMISSIBLE_UNREACHABLE
# ---------------------------------------------------------------------------
async def test_tier4_unreachable_paywall_zero_penalty(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()

    async def _must_not_call_llm(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("llm_client.call_json must NOT be invoked for Tier 4 unreachable sources")

    monkeypatch.setattr(llm, "call_json", _must_not_call_llm)
    bailiff = BailiffService(llm_client=llm)

    exhibits = await bailiff.verify_exhibits(
        [
            (
                "P-2",
                Side.prosecution,
                TrialRound.opening,
                RawExhibitSubmission(
                    argument="The restricted editorial questioned supplement efficacy.",
                    quote="Editorial boards noted lack of long-term outcomes across commercial trials.",
                    source_id="SRC-2",  # fetch_status == "paywalled"
                ),
            )
        ],
        _sample_docket(),
    )
    ex = exhibits[0]
    assert ex.bailiff.tier == BailiffStatus.INADMISSIBLE_UNREACHABLE
    assert ex.bailiff.credibility_penalty == 0
    assert ex.bailiff.meter_delta == 0.0
    assert ex.bailiff.fuzzy_match_score == 0.0
    assert ex.is_admitted is False and ex.is_struck is True


# ---------------------------------------------------------------------------
# 5. ADMITTED — Positive meter delta math
# ---------------------------------------------------------------------------
async def test_admitted_exhibit_positive_meter_delta(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()

    async def _mock_call_json(role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        parsed = BailiffBatchOutput(
            assessments=[
                BailiffItemAssessment(
                    exhibit_id="P-1",
                    verdict="ADMITTED",
                    verification_strength=0.75,
                    rationale="Quote and surrounding human Phase I context directly support counsel's point.",
                )
            ]
        )
        return LLMCallResult(parsed, "openai/gpt-oss-20b", "OpenAI GPT-OSS", "groq", False, 25)

    monkeypatch.setattr(llm, "call_json", _mock_call_json)
    bailiff = BailiffService(llm_client=llm)

    quote = "Independent Phase I safety trials at tolerated human doses (15 mg/day) detected zero statistically significant change in body weight"
    exhibits = await bailiff.verify_exhibits(
        [
            (
                "P-1",
                Side.prosecution,
                TrialRound.opening,
                RawExhibitSubmission(
                    argument="Tolerated human clinical doses produced no significant weight change over 12 weeks.",
                    quote=quote,
                    source_id="SRC-1",
                ),
            )
        ],
        _sample_docket(),
    )
    ex = exhibits[0]
    assert ex.bailiff.tier == BailiffStatus.ADMITTED
    assert ex.bailiff.credibility_penalty == 0
    assert ex.bailiff.meter_delta == 11.0  # 8.0 + 4.0 * 0.75
    assert ex.is_admitted is True and ex.is_struck is False


async def test_single_batched_call_and_missing_id_default_resilience(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = _offline_llm()
    llm_calls = 0

    async def _mock_call_json(role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        nonlocal llm_calls
        llm_calls += 1
        # Intentionally omit P-2 from LLM batch response to test safe default to ADMITTED (0.6 -> 10.4)
        parsed = BailiffBatchOutput(
            assessments=[
                BailiffItemAssessment(
                    exhibit_id="P-1",
                    verdict="ADMITTED",
                    verification_strength=0.5,
                    rationale="Grounded quote.",
                )
            ]
        )
        return LLMCallResult(parsed, "openai/gpt-oss-20b", "OpenAI GPT-OSS", "groq", False, 20)

    monkeypatch.setattr(llm, "call_json", _mock_call_json)
    bailiff = BailiffService(llm_client=llm)

    q1 = "Independent Phase I safety trials at tolerated human doses (15 mg/day) detected zero statistically significant change"
    q2 = "hepatotoxicity markers including serum ALT and AST rose three-fold in the high-dose murine arm"

    exhibits = await bailiff.verify_exhibits(
        [
            ("P-1", Side.prosecution, TrialRound.opening, RawExhibitSubmission(argument="No human change.", quote=q1, source_id="SRC-1")),
            ("D-1", Side.defence, TrialRound.opening, RawExhibitSubmission(argument="Paywalled.", quote="any quote", source_id="SRC-2")),
            ("P-2", Side.prosecution, TrialRound.opening, RawExhibitSubmission(argument="Murine liver markers rose.", quote=q2, source_id="SRC-1")),
        ],
        _sample_docket(),
    )

    assert llm_calls == 1  # Strictly ONE batched LLM call for both passing exhibits
    assert [e.exhibit_id for e in exhibits] == ["P-1", "D-1", "P-2"]
    assert exhibits[0].bailiff.meter_delta == 10.0
    assert exhibits[1].bailiff.tier == BailiffStatus.INADMISSIBLE_UNREACHABLE
    assert exhibits[2].bailiff.tier == BailiffStatus.ADMITTED
    assert exhibits[2].bailiff.verification_strength == 0.6
    assert exhibits[2].bailiff.meter_delta == 10.4
