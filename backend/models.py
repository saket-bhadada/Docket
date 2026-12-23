"""PERJURY frozen data contract (Pydantic v2).

Every later phase (Bailiff, Lawyers, Jury, API, frontend) depends on these
exact names. Do not rename fields or enum values.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", use_enum_values=False)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class TrialMode(str, Enum):
    claim = "claim"
    chatbot_audit = "chatbot_audit"
    CLAIM = "claim"
    CHATBOT_AUDIT = "chatbot_audit"


class Side(str, Enum):
    prosecution = "prosecution"
    defence = "defence"


class TrialRound(str, Enum):
    opening = "opening"
    cross_exam = "cross_exam"


class BailiffStatus(str, Enum):
    ADMITTED = "ADMITTED"
    CONTESTED = "CONTESTED"
    PERJURY_FABRICATED = "PERJURY_FABRICATED"
    PERJURY_CONTEXT_AMPUTATION = "PERJURY_CONTEXT_AMPUTATION"
    PERJURY_OVERREACH = "PERJURY_OVERREACH"
    INADMISSIBLE_UNREACHABLE = "INADMISSIBLE_UNREACHABLE"


class VerdictLabel(str, Enum):
    SUPPORTED = "SUPPORTED"
    REFUTED = "REFUTED"
    UNVERIFIABLE = "UNVERIFIABLE"


class JuryConsensus(str, Enum):
    UNANIMOUS = "UNANIMOUS"
    SPLIT = "SPLIT"
    HUNG_JURY = "HUNG_JURY"


FinalVerdict = VerdictLabel | Literal["HUNG_JURY"]
FetchStatus = Literal["ok", "unreachable", "paywalled", "timeout"]
SourceOrigin = Literal["web_search", "tavily_search", "chatbot_citation"]


# ---------------------------------------------------------------------------
# Request & discovery
# ---------------------------------------------------------------------------
class TrialRequest(_Base):
    mode: TrialMode = TrialMode.claim
    input_text: str = Field(..., min_length=8, max_length=6000)
    cached_case_id: str | None = None

    @field_validator("input_text", mode="before")
    @classmethod
    def _strip_input_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class SourceSummary(_Base):
    source_id: str
    url: str
    title: str
    domain: str
    char_count: int = Field(ge=0)
    fetch_status: FetchStatus
    origin: SourceOrigin


class SourceDocument(_Base):
    source_id: str
    url: str
    title: str
    domain: str
    cleaned_text: str
    fetch_status: FetchStatus = "ok"
    origin: SourceOrigin = "web_search"

    def to_summary(self) -> SourceSummary:
        return SourceSummary(
            source_id=self.source_id,
            url=self.url,
            title=self.title,
            domain=self.domain,
            char_count=len(self.cleaned_text),
            fetch_status=self.fetch_status,
            origin=self.origin,
        )


# ---------------------------------------------------------------------------
# Exhibits & Bailiff
# ---------------------------------------------------------------------------
class RawExhibitSubmission(_Base):
    argument: str
    quote: str
    source_id: str


class ContextDiff(_Base):
    window_text: str
    quote_start: int = Field(ge=0)
    quote_end: int = Field(ge=0)
    omitted_sentence: str
    omitted_start: int | None = None
    omitted_end: int | None = None
    contradiction_reason: str


class BailiffVerdict(_Base):
    tier: BailiffStatus
    fuzzy_match_score: float = Field(ge=0.0, le=100.0)
    credibility_penalty: int
    meter_delta: float
    verification_strength: float = Field(ge=0.0, le=1.0)
    rationale: str
    context_diff: ContextDiff | None = None


class Exhibit(_Base):
    exhibit_id: str
    side: Side
    round: TrialRound
    argument: str
    quote: str
    source_id: str
    source_url: str | None = None
    source_title: str | None = None
    bailiff: BailiffVerdict
    is_admitted: bool
    is_struck: bool


class CredibilityLedger(_Base):
    prosecution: int = 100
    defence: int = 100
    prosecution_strikes: int = Field(default=0, ge=0)
    defence_strikes: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Jury
# ---------------------------------------------------------------------------
class JurorVote(_Base):
    juror_id: str
    model_id: str
    model_family: str
    used_fallback: bool = False
    verdict: VerdictLabel
    confidence: float = Field(ge=0.0, le=1.0)
    decisive_exhibit_ids: list[str] = Field(default_factory=list)
    one_line_reasoning: str


class JuryRuling(_Base):
    consensus: JuryConsensus
    final_verdict: FinalVerdict
    avg_confidence: float = Field(ge=0.0, le=1.0)
    final_meter_score: float
    votes: list[JurorVote]
    dissenting_vote: JurorVote | None = None
    contradiction_summary: str | None = None


# ---------------------------------------------------------------------------
# Counterfactuals
# ---------------------------------------------------------------------------
class ReVoteRequest(_Base):
    trial_id: str
    removed_exhibit_ids: list[str] = Field(default_factory=list)
    reinstated_exhibit_ids: list[str] = Field(default_factory=list)
    claim_fallback: str | None = None
    exhibits_fallback: list[Exhibit] | None = None
    credibility_fallback: CredibilityLedger | None = None
    original_verdict_fallback: FinalVerdict | None = None


class ReVoteResponse(_Base):
    trial_id: str
    original_verdict: FinalVerdict
    new_ruling: JuryRuling
    verdict_flipped: bool
    meter_shift: float
    # Maps exhibit_id -> badge (e.g. {"P-1": "KEYSTONE_EVIDENCE"}).
    badges_awarded: dict[str, str] = Field(default_factory=dict)

    @field_validator("badges_awarded", mode="before")
    @classmethod
    def _coerce_legacy_badge_list(cls, value: Any) -> Any:
        """Back-compat: accept the Phase 1 list form (["P-1:KEYSTONE_EVIDENCE"] or ["Badge"])."""
        if isinstance(value, list):
            out: dict[str, str] = {}
            for item in value:
                key, sep, badge = str(item).partition(":")
                out[key.strip()] = badge.strip() if sep else str(item)
            return out
        return value


class StressTestRequest(_Base):
    trial_id: str
    max_exhibits_to_test: int = Field(default=4, ge=1, le=20)
    claim_fallback: str | None = None
    exhibits_fallback: list[Exhibit] | None = None
    credibility_fallback: CredibilityLedger | None = None
    original_verdict_fallback: FinalVerdict | None = None


class ExhibitFragility(_Base):
    exhibit_id: str
    action: Literal["removed", "reinstated"]
    verdict_flipped: bool
    new_verdict: FinalVerdict
    new_meter_score: float
    badge: str | None = None


class StressTestResponse(_Base):
    trial_id: str
    classification: str
    keystone_exhibit_ids: list[str] = Field(default_factory=list)
    verdict_saving_objection_ids: list[str] = Field(default_factory=list)
    results: list[ExhibitFragility] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# SSE envelope
# ---------------------------------------------------------------------------
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SSEEvent(_Base):
    event: str = Field(min_length=1, pattern=r"^[^\r\n]+$")
    trial_id: str
    timestamp: datetime = Field(default_factory=_utc_now)
    data: dict[str, Any] = Field(default_factory=dict)

    def to_sse_wire(self) -> str:
        return f"event: {self.event}\ndata: {self.model_dump_json()}\n\n"


# ---------------------------------------------------------------------------
# Phase 4: Instant Case Cache & Stratified Benchmark (additive)
# ---------------------------------------------------------------------------
class CachedCaseMeta(_Base):
    case_id: str
    title: str
    subtitle: str
    mode: TrialMode
    highlight_badge: str
    input_text: str
    verdict_preview: str


class CachedCaseFile(_Base):
    meta: CachedCaseMeta
    stored_trial: dict[str, Any]
    events: list[dict[str, Any]]


class BenchmarkSideSummary(_Base):
    verdict_accuracy: float = Field(ge=0.0, le=1.0)
    unsupported_citation_rate: float = Field(ge=0.0, le=1.0)
    avg_confidence: float = Field(ge=0.0, le=1.0)
    avg_latency_ms: float = Field(ge=0.0)
    by_stratum: dict[str, dict[str, Any]] = Field(default_factory=dict)


class BenchmarkResponse(_Base):
    model_config = ConfigDict(extra="allow", use_enum_values=False, populate_by_name=True)

    status: Literal["ready", "pending"]
    claims_count: int | None = None
    stratum_counts: dict[str, int] | None = None
    message: str | None = None
    total_evaluated: int | None = None
    generated_at: str | None = None
    benchmark_model_config: dict[str, Any] | None = Field(default=None, alias="model_config")
    baseline: BenchmarkSideSummary | None = None
    perjury: BenchmarkSideSummary | None = None
    perjury_breakdown: dict[str, int] | None = None
    hung_jury_calibration: dict[str, int] | None = None
    records: list[dict[str, Any]] | None = None
