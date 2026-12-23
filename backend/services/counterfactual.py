""""Collapse the Case" engine: counterfactual re-votes and fragility stress tests.

- Re-vote: pull admitted exhibits and/or reinstate perjury-struck exhibits
  ("What If the Lie Passed?") and ask the blind jury again.
- Stress test: leave-one-out over decisive admitted exhibits plus
  reinstate-one over the most severe perjury strikes.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Protocol, Sequence

from backend.models import (
    BailiffStatus,
    CredibilityLedger,
    Exhibit,
    ExhibitFragility,
    FinalVerdict,
    JuryRuling,
    ReVoteRequest,
    ReVoteResponse,
    Side,
    StressTestRequest,
    StressTestResponse,
    VerdictLabel,
)
from backend.store.memory import TrialStore

logger = logging.getLogger("perjury.counterfactual")

KEYSTONE_BADGE = "KEYSTONE_EVIDENCE"
VERDICT_SAVING_BADGE = "VERDICT_SAVING_OBJECTION"
FRAGILE_CLASSIFICATION = "FRAGILE — Single Point of Failure"
ROBUST_CLASSIFICATION = "ROBUST"
STRESS_TEST_CONCURRENCY = 2

REINSTATABLE_TIERS = {BailiffStatus.PERJURY_FABRICATED, BailiffStatus.PERJURY_CONTEXT_AMPUTATION}


class TrialNotFoundError(LookupError):
    """Trial is neither in RAM nor reconstructable from request fallbacks."""


class _JuryLike(Protocol):
    async def deliberate(
        self,
        claim: str,
        active_exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        reinstated_ids: set[str] | None = None,
    ) -> JuryRuling: ...


def _verdict_str(value: VerdictLabel | str | None) -> str:
    """Normalize verdict enum/string to canonical uppercase string ('SUPPORTED', 'REFUTED', 'UNVERIFIABLE', 'HUNG_JURY')."""
    if value is None:
        return "HUNG_JURY"
    raw = value.value if hasattr(value, "value") else str(value).strip().upper()
    if raw in {"SUPPORTED", "REFUTED", "UNVERIFIABLE", "HUNG_JURY"}:
        return raw
    return "HUNG_JURY"


def _to_final_verdict(verdict_str: str) -> FinalVerdict:
    if verdict_str == "HUNG_JURY":
        return "HUNG_JURY"
    return VerdictLabel(verdict_str)


def build_counterfactual_record(
    exhibits: list[Exhibit],
    credibility: CredibilityLedger,
    removed_ids: list[str],
    reinstated_ids: list[str],
) -> tuple[list[Exhibit], CredibilityLedger]:
    removed = set(removed_ids)
    active = [e for e in exhibits if e.is_admitted and e.exhibit_id not in removed]
    active_ids = {e.exhibit_id for e in active}
    by_id = {e.exhibit_id: e for e in exhibits}

    ledger = credibility.model_copy(deep=True)
    for eid in dict.fromkeys(reinstated_ids):  # dedupe, keep order
        ex = by_id.get(eid)
        if ex is None or eid in active_ids or ex.bailiff.tier not in REINSTATABLE_TIERS:
            continue
        active.append(ex)
        active_ids.add(eid)
        restore = abs(int(ex.bailiff.credibility_penalty))
        if ex.side == Side.prosecution:
            ledger.prosecution = min(100, ledger.prosecution + restore)
            ledger.prosecution_strikes = max(0, ledger.prosecution_strikes - 1)
        else:
            ledger.defence = min(100, ledger.defence + restore)
            ledger.defence_strikes = max(0, ledger.defence_strikes - 1)
    return active, ledger


class CounterfactualService:
    def __init__(self, jury_service: _JuryLike, trial_store: TrialStore) -> None:
        self.jury_service = jury_service
        self.trial_store = trial_store

    # -- context -------------------------------------------------------------
    def _resolve_trial_context(
        self,
        trial_id: str,
        claim_fallback: str | None,
        exhibits_fallback: list[Exhibit] | None,
        credibility_fallback: CredibilityLedger | None,
        original_verdict_fallback: VerdictLabel | str | None,
    ) -> tuple[str, list[Exhibit], CredibilityLedger, str, float, JuryRuling | None]:
        trial = self.trial_store.get(trial_id)
        if trial is not None:
            if trial.ruling is not None:
                fv = trial.ruling.final_verdict
                original = str(fv.value if hasattr(fv, "value") else fv)
                return (
                    trial.input_text,
                    trial.exhibits,
                    trial.credibility,
                    _verdict_str(original),
                    trial.ruling.final_meter_score,
                    trial.ruling,
                )
            return (
                trial.input_text,
                trial.exhibits,
                trial.credibility,
                _verdict_str(original_verdict_fallback),
                trial.meter_score,
                None,
            )

        if claim_fallback and exhibits_fallback is not None:
            return (
                claim_fallback,
                list(exhibits_fallback),
                credibility_fallback or CredibilityLedger(),
                _verdict_str(original_verdict_fallback or "HUNG_JURY"),
                50.0,
                None,
            )
        raise TrialNotFoundError(
            f"Trial {trial_id!r} not found in memory and no claim_fallback/exhibits_fallback supplied."
        )

    async def _evaluate(
        self,
        claim: str,
        exhibits: list[Exhibit],
        credibility: CredibilityLedger,
        removed_ids: list[str],
        reinstated_ids: list[str],
    ) -> tuple[JuryRuling, list[str]]:
        active, adj_cred = build_counterfactual_record(exhibits, credibility, removed_ids, reinstated_ids)
        active_ids = {e.exhibit_id for e in active}
        applied_reinstated = [eid for eid in reinstated_ids if eid in active_ids]
        ruling = await self.jury_service.deliberate(
            claim, active, adj_cred, reinstated_ids=set(applied_reinstated)
        )
        return ruling, applied_reinstated

    # -- re-vote -------------------------------------------------------------
    async def run_re_vote(self, request: ReVoteRequest) -> ReVoteResponse:
        claim, exhibits, cred, original_key, original_meter, _ = self._resolve_trial_context(
            request.trial_id,
            request.claim_fallback,
            request.exhibits_fallback,
            request.credibility_fallback,
            request.original_verdict_fallback,
        )
        known_ids = {e.exhibit_id for e in exhibits}
        admitted_ids = {e.exhibit_id for e in exhibits if e.is_admitted}
        removed = [eid for eid in dict.fromkeys(request.removed_exhibit_ids) if eid in admitted_ids]

        new_ruling, applied_reinstated = await self._evaluate(
            claim, exhibits, cred, removed, list(dict.fromkeys(request.reinstated_exhibit_ids))
        )
        new_key = _verdict_str(new_ruling.final_verdict)
        verdict_flipped = new_key != original_key
        meter_shift = round(new_ruling.final_meter_score - original_meter, 1)

        badges: dict[str, str] = {}
        if verdict_flipped:
            for eid in removed:
                badges[eid] = KEYSTONE_BADGE
            for eid in applied_reinstated:
                badges[eid] = VERDICT_SAVING_BADGE

        ignored = (set(request.removed_exhibit_ids) - set(removed)) | (
            set(request.reinstated_exhibit_ids) - set(applied_reinstated)
        )
        if ignored:
            logger.info("Re-vote %s ignored non-applicable IDs: %s (known=%s)", request.trial_id, sorted(ignored), sorted(known_ids))

        return ReVoteResponse(
            trial_id=request.trial_id,
            original_verdict=_to_final_verdict(original_key),
            new_ruling=new_ruling,
            verdict_flipped=verdict_flipped,
            meter_shift=meter_shift,
            badges_awarded=badges,
        )

    # -- stress test ---------------------------------------------------------
    @staticmethod
    def _select_scenarios(
        exhibits: Sequence[Exhibit],
        original_ruling: JuryRuling | None,
        max_n: int,
    ) -> tuple[list[Exhibit], list[Exhibit]]:
        citations: Counter[str] = Counter()
        if original_ruling is not None:
            for vote in original_ruling.votes:
                citations.update(set(vote.decisive_exhibit_ids))

        admitted = [e for e in exhibits if e.is_admitted]
        removal_cands = sorted(
            admitted,
            key=lambda e: (-citations.get(e.exhibit_id, 0), -abs(e.bailiff.meter_delta), e.exhibit_id),
        )
        struck_cands = sorted(
            (e for e in exhibits if not e.is_admitted and e.bailiff.tier in REINSTATABLE_TIERS),
            key=lambda e: (e.bailiff.credibility_penalty, e.exhibit_id),  # -25 before -20
        )

        struck_quota = min(len(struck_cands), 2, max(0, max_n - 1))
        removal_selected = removal_cands[: max(1, max_n - struck_quota)]
        struck_selected = struck_cands[: max(0, min(2, max_n - len(removal_selected)))]
        return removal_selected, struck_selected

    async def run_stress_test(self, request: StressTestRequest) -> StressTestResponse:
        claim, exhibits, cred, original_key, _original_meter, original_ruling = self._resolve_trial_context(
            request.trial_id,
            request.claim_fallback,
            request.exhibits_fallback,
            request.credibility_fallback,
            request.original_verdict_fallback,
        )
        to_remove, to_reinstate = self._select_scenarios(exhibits, original_ruling, request.max_exhibits_to_test)
        sem = asyncio.Semaphore(STRESS_TEST_CONCURRENCY)

        async def _scenario(ex: Exhibit, action: str) -> ExhibitFragility:
            async with sem:
                removed = [ex.exhibit_id] if action == "removed" else []
                reinstated = [ex.exhibit_id] if action == "reinstated" else []
                ruling, _ = await self._evaluate(claim, exhibits, cred, removed, reinstated)
            flipped = _verdict_str(ruling.final_verdict) != original_key
            badge = None
            if flipped:
                badge = KEYSTONE_BADGE if action == "removed" else VERDICT_SAVING_BADGE
            return ExhibitFragility(
                exhibit_id=ex.exhibit_id,
                action=action,  # type: ignore[arg-type]
                verdict_flipped=flipped,
                new_verdict=ruling.final_verdict,
                new_meter_score=ruling.final_meter_score,
                badge=badge,
            )

        jobs = [_scenario(e, "removed") for e in to_remove] + [_scenario(e, "reinstated") for e in to_reinstate]
        outcomes = await asyncio.gather(*jobs, return_exceptions=True)

        results: list[ExhibitFragility] = []
        for out in outcomes:
            if isinstance(out, BaseException):
                logger.warning("Stress-test scenario failed for %s: %s", request.trial_id, out)
                continue
            results.append(out)

        keystones = [r.exhibit_id for r in results if r.action == "removed" and r.verdict_flipped]
        saving = [r.exhibit_id for r in results if r.action == "reinstated" and r.verdict_flipped]
        return StressTestResponse(
            trial_id=request.trial_id,
            classification=FRAGILE_CLASSIFICATION if keystones else ROBUST_CLASSIFICATION,
            keystone_exhibit_ids=keystones,
            verdict_saving_objection_ids=saving,
            results=results,
        )
