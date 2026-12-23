"""Verification Gate 3 — Blind Jury, TrialStore, Counterfactual engine, SSE verdict stream."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

import backend.main as main_module
from backend.config import Settings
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
    Side,
    SourceDocument,
    StressTestRequest,
    TrialMode,
    TrialRequest,
    TrialRound,
    VerdictLabel,
)
from backend.services.counterfactual import (
    FRAGILE_CLASSIFICATION,
    ROBUST_CLASSIFICATION,
    CounterfactualService,
    TrialNotFoundError,
    build_counterfactual_record,
)
from backend.services.jury import (
    NO_EXHIBITS_SUMMARY,
    JuryService,
    RawJurorOutput,
    aggregate_jury_votes,
)
from backend.services.llm_client import LLMCallResult, LLMClient
from backend.services.trial_runner import TrialRunner
from backend.store.memory import StoredTrial, TrialStore

LIVE = bool(os.getenv("RUN_LIVE_TESTS"))


# ---------------------------------------------------------------------------
# Fixtures / builders
# ---------------------------------------------------------------------------
def _vote(jid: str, verdict: VerdictLabel, conf: float, reasoning: str = "Reasoning.", decisive: list[str] | None = None) -> JurorVote:
    return JurorVote(
        juror_id=jid,
        model_id=f"model-{jid}",
        model_family="Test",
        verdict=verdict,
        confidence=conf,
        decisive_exhibit_ids=decisive or [],
        one_line_reasoning=reasoning,
    )


def _exhibit(
    eid: str,
    side: Side,
    tier: BailiffStatus,
    *,
    quote: str | None = None,
    meter_delta: float | None = None,
) -> Exhibit:
    table = {
        BailiffStatus.ADMITTED: (0, 10.0, True, False),
        BailiffStatus.PERJURY_OVERREACH: (-10, -10.0, True, False),
        BailiffStatus.PERJURY_CONTEXT_AMPUTATION: (-20, -12.0, False, True),
        BailiffStatus.PERJURY_FABRICATED: (-25, -15.0, False, True),
        BailiffStatus.INADMISSIBLE_UNREACHABLE: (0, 0.0, False, True),
    }
    penalty, delta, admitted, struck = table[tier]
    diff = None
    if tier == BailiffStatus.PERJURY_CONTEXT_AMPUTATION:
        diff = ContextDiff(
            window_text="Quote text. However, caveat.",
            quote_start=0,
            quote_end=11,
            omitted_sentence="However, caveat.",
            omitted_start=12,
            omitted_end=28,
            contradiction_reason="Caveat.",
        )
    return Exhibit(
        exhibit_id=eid,
        side=side,
        round=TrialRound.opening,
        argument=f"Argument for {eid}.",
        quote=quote or f"Verbatim quote supporting exhibit {eid} from the study.",
        source_id="SRC-1",
        source_url="https://example.org/study",
        source_title="Example Study",
        bailiff=BailiffVerdict(
            tier=tier,
            fuzzy_match_score=95.0 if tier != BailiffStatus.PERJURY_FABRICATED else 20.0,
            credibility_penalty=penalty,
            meter_delta=meter_delta if meter_delta is not None else delta,
            verification_strength=0.8 if admitted else 0.0,
            rationale="Test.",
            context_diff=diff,
        ),
        is_admitted=admitted,
        is_struck=struck,
    )


def _ruling(verdict: VerdictLabel, conf: float = 0.8) -> JuryRuling:
    return aggregate_jury_votes([_vote(f"juror_{i}", verdict, conf) for i in (1, 2, 3)])


class _FakeJuryLLM:
    """Fake LLMClient.call_json: each juror role returns a scripted verdict and records prompts."""

    def __init__(self, script: dict[str, tuple[VerdictLabel, float, list[str]]], fail_roles: set[str] | None = None):
        self.script = script
        self.fail_roles = fail_roles or set()
        self.prompts: list[str] = []

    async def call_json(self, role: str, system_prompt: str, user_prompt: str, schema: Any, **_: Any) -> Any:
        self.prompts.append(user_prompt)
        if role in self.fail_roles:
            raise RuntimeError(f"simulated outage for {role}")
        verdict, conf, decisive = self.script[role]
        parsed = schema.model_validate(
            {"verdict": verdict.value, "confidence": conf, "decisive_exhibit_ids": decisive, "one_line_reasoning": f"{role} weighed the record."}
        )
        return LLMCallResult(parsed, f"model/{role}", f"Family-{role}", "groq", False, 12)

    async def aclose(self) -> None:
        return None


class _ScriptedJury:
    """Mock jury: decides based on which exhibit IDs are active and the credibility passed in."""

    def __init__(self, decide):
        self.decide = decide
        self.calls: list[dict[str, Any]] = []

    async def deliberate(self, claim, active_exhibits, credibility, reinstated_ids=None) -> JuryRuling:
        ids = {e.exhibit_id for e in active_exhibits}
        self.calls.append({"ids": ids, "credibility": credibility, "reinstated": set(reinstated_ids or set())})
        return self.decide(ids, credibility)


def _base_exhibits() -> list[Exhibit]:
    return [
        _exhibit("P-1", Side.prosecution, BailiffStatus.ADMITTED, meter_delta=12.0),
        _exhibit("P-2", Side.prosecution, BailiffStatus.ADMITTED, meter_delta=9.0),
        _exhibit("D-1", Side.defence, BailiffStatus.ADMITTED, meter_delta=10.0),
        _exhibit("D-2", Side.defence, BailiffStatus.PERJURY_FABRICATED),
        _exhibit("D-3", Side.defence, BailiffStatus.PERJURY_CONTEXT_AMPUTATION),
    ]


def _stored(trial_id: str, ruling: JuryRuling, exhibits: list[Exhibit] | None = None, cred: CredibilityLedger | None = None) -> StoredTrial:
    return StoredTrial(
        trial_id=trial_id,
        mode=TrialMode.claim,
        input_text="Coffee reduces mortality by 30%",
        sources=[],
        exhibits=exhibits or _base_exhibits(),
        credibility=cred or CredibilityLedger(defence=55, defence_strikes=2),
        ruling=ruling,
        meter_score=ruling.final_meter_score,
    )


# ---------------------------------------------------------------------------
# 1. Jury consensus
# ---------------------------------------------------------------------------
def test_jury_unanimous_3_0() -> None:
    r = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.SUPPORTED, 0.9),
        _vote("juror_2", VerdictLabel.SUPPORTED, 0.85),
        _vote("juror_3", VerdictLabel.SUPPORTED, 0.8),
    ])
    assert r.consensus == JuryConsensus.UNANIMOUS
    assert r.final_verdict == VerdictLabel.SUPPORTED
    assert r.avg_confidence == 0.85
    assert r.final_meter_score == 92.5 and r.final_meter_score > 90
    assert r.dissenting_vote is None


def test_jury_split_2_1_with_dissent() -> None:
    dissenter = _vote("juror_3", VerdictLabel.SUPPORTED, 0.6, "Cohort data shows a real association.")
    r = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.REFUTED, 0.8),
        _vote("juror_2", VerdictLabel.REFUTED, 0.7),
        dissenter,
    ])
    assert r.consensus == JuryConsensus.SPLIT
    assert r.final_verdict == VerdictLabel.REFUTED
    assert r.dissenting_vote == dissenter
    assert r.avg_confidence == 0.7
    # (10 + 15 + 80) / 3 = 35.0
    assert r.final_meter_score == 35.0


def test_jury_hung_low_confidence() -> None:
    r = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.SUPPORTED, 0.5, "Weak link."),
        _vote("juror_2", VerdictLabel.SUPPORTED, 0.55, "Only observational."),
        _vote("juror_3", VerdictLabel.SUPPORTED, 0.45, "Thin record."),
    ])
    assert r.consensus == JuryConsensus.HUNG_JURY
    assert r.final_verdict == "HUNG_JURY"
    assert r.avg_confidence == 0.5
    assert r.contradiction_summary and "0.50" in r.contradiction_summary
    assert "Only observational" in r.contradiction_summary


def test_jury_hung_three_way_split() -> None:
    r = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.SUPPORTED, 0.9, "Strong cohort evidence."),
        _vote("juror_2", VerdictLabel.REFUTED, 0.9, "The 30% figure is fabricated."),
        _vote("juror_3", VerdictLabel.UNVERIFIABLE, 0.9, "Record is balanced."),
    ])
    assert r.consensus == JuryConsensus.HUNG_JURY
    assert r.final_verdict == "HUNG_JURY"
    assert r.dissenting_vote is None
    assert r.contradiction_summary and "no majority" in r.contradiction_summary
    assert "30% figure" in r.contradiction_summary

    # Majority UNVERIFIABLE is also hung
    r2 = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.UNVERIFIABLE, 0.9),
        _vote("juror_2", VerdictLabel.UNVERIFIABLE, 0.9),
        _vote("juror_3", VerdictLabel.SUPPORTED, 0.9),
    ])
    assert r2.consensus == JuryConsensus.HUNG_JURY
    assert aggregate_jury_votes([]).consensus == JuryConsensus.HUNG_JURY


async def test_jury_blindness_excludes_struck_exhibits() -> None:
    struck_quote = "SECRET FABRICATED QUOTE that the bailiff struck from the record entirely."
    exhibits = [
        _exhibit("P-1", Side.prosecution, BailiffStatus.ADMITTED),
        _exhibit("D-1", Side.defence, BailiffStatus.PERJURY_OVERREACH),
        _exhibit("D-2", Side.defence, BailiffStatus.PERJURY_FABRICATED, quote=struck_quote),
    ]
    fake = _FakeJuryLLM({
        "juror_1": (VerdictLabel.REFUTED, 0.8, ["P-1", "D-2", "X-99"]),
        "juror_2": (VerdictLabel.REFUTED, 0.7, ["P-1"]),
        "juror_3": (VerdictLabel.SUPPORTED, 0.6, ["D-1"]),
    })
    jury = JuryService(llm_client=fake)  # type: ignore[arg-type]

    # Even if a caller passes struck exhibits, the jury must not show them.
    ruling = await jury.deliberate("claim", exhibits, CredibilityLedger(defence=75, defence_strikes=1))
    assert len(fake.prompts) == 3
    for prompt in fake.prompts:
        assert struck_quote not in prompt and '"D-2"' not in prompt
        assert "CONTESTED (Overreach penalty)" in prompt
        assert '"perjury_strikes": 1' in prompt
    assert ruling.consensus == JuryConsensus.SPLIT
    juror_1 = next(v for v in ruling.votes if v.juror_id == "juror_1")
    assert juror_1.decisive_exhibit_ids == ["P-1"]  # hallucinated / struck IDs filtered

    # Zero active exhibits -> deterministic HUNG_JURY, no LLM calls
    fake.prompts.clear()
    empty = await jury.deliberate("claim", [exhibits[2]], CredibilityLedger())
    assert fake.prompts == []
    assert empty.consensus == JuryConsensus.HUNG_JURY
    assert empty.avg_confidence == 0.0 and empty.final_meter_score == 50.0
    assert empty.contradiction_summary == NO_EXHIBITS_SUMMARY

    stream_items = [i async for i in jury.deliberate_stream("claim", [], CredibilityLedger())]
    assert len(stream_items) == 1 and isinstance(stream_items[0], JuryRuling)


async def test_juror_outage_and_output_coercion() -> None:
    fake = _FakeJuryLLM(
        {"juror_1": (VerdictLabel.SUPPORTED, 0.9, []), "juror_2": (VerdictLabel.SUPPORTED, 0.8, [])},
        fail_roles={"juror_3"},
    )
    jury = JuryService(llm_client=fake)  # type: ignore[arg-type]
    items = [i async for i in jury.deliberate_stream("claim", [_exhibit("P-1", Side.prosecution, BailiffStatus.ADMITTED)], CredibilityLedger())]
    votes = [i for i in items if isinstance(i, JurorVote)]
    assert len(votes) == 3 and isinstance(items[-1], JuryRuling)
    down = next(v for v in votes if v.juror_id == "juror_3")
    assert down.used_fallback and down.verdict == VerdictLabel.UNVERIFIABLE and down.confidence == 0.0
    # 0.9 + 0.8 + 0.0 = 0.567 avg -> hung on low confidence
    assert items[-1].consensus == JuryConsensus.HUNG_JURY

    coerced = RawJurorOutput.model_validate(
        {"verdict": "supported", "confidence": 85, "decisive_exhibit_ids": [], "one_line_reasoning": "x" * 400}
    )
    assert coerced.verdict == VerdictLabel.SUPPORTED and coerced.confidence == 0.85
    assert len(coerced.one_line_reasoning) == 280


# ---------------------------------------------------------------------------
# 2. TrialStore
# ---------------------------------------------------------------------------
def test_trial_store_lru_eviction_and_ttl() -> None:
    now = [1000.0]
    store = TrialStore(max_trials=2, ttl_seconds=60, clock=lambda: now[0])
    ruling = _ruling(VerdictLabel.REFUTED)

    def mk(tid: str) -> StoredTrial:
        t = _stored(tid, ruling)
        t.created_at = now[0]
        return t

    store.save(mk("t1"))
    store.save(mk("t2"))
    assert store.get("t1") is not None  # t1 becomes most-recently used
    store.save(mk("t3"))  # evicts LRU = t2
    assert store.get("t2") is None
    assert store.get("t1") is not None and store.get("t3") is not None
    assert store.count() == 2

    now[0] += 61
    assert store.get("t1") is None  # expired
    assert store.count() == 0
    store.save(mk("t4"))
    store.delete("t4")
    assert store.count() == 0


# ---------------------------------------------------------------------------
# 3. Counterfactual forensics
# ---------------------------------------------------------------------------
async def test_revote_pull_exhibit_awards_keystone() -> None:
    store = TrialStore()
    store.save(_stored("tr_keystone", _ruling(VerdictLabel.REFUTED)))
    jury = _ScriptedJury(lambda ids, cred: _ruling(VerdictLabel.REFUTED) if "P-1" in ids else _ruling(VerdictLabel.SUPPORTED))
    svc = CounterfactualService(jury, store)  # type: ignore[arg-type]

    resp = await svc.run_re_vote(ReVoteRequest(trial_id="tr_keystone", removed_exhibit_ids=["P-1"]))
    assert resp.original_verdict == VerdictLabel.REFUTED
    assert resp.new_ruling.final_verdict == VerdictLabel.SUPPORTED
    assert resp.verdict_flipped is True
    assert resp.badges_awarded == {"P-1": "KEYSTONE_EVIDENCE"}
    assert resp.meter_shift > 0
    assert jury.calls[0]["ids"] == {"P-2", "D-1"}

    # Non-flipping pull awards nothing
    resp2 = await svc.run_re_vote(ReVoteRequest(trial_id="tr_keystone", removed_exhibit_ids=["P-2"]))
    assert resp2.verdict_flipped is False and resp2.badges_awarded == {}


async def test_revote_what_if_lie_passed_awards_verdict_saving_objection() -> None:
    store = TrialStore()
    store.save(_stored("tr_lie", _ruling(VerdictLabel.REFUTED), cred=CredibilityLedger(defence=55, defence_strikes=2)))
    jury = _ScriptedJury(lambda ids, cred: _ruling(VerdictLabel.SUPPORTED) if "D-2" in ids else _ruling(VerdictLabel.REFUTED))
    svc = CounterfactualService(jury, store)  # type: ignore[arg-type]

    resp = await svc.run_re_vote(ReVoteRequest(trial_id="tr_lie", reinstated_exhibit_ids=["D-2"]))
    assert resp.verdict_flipped is True
    assert resp.badges_awarded == {"D-2": "VERDICT_SAVING_OBJECTION"}
    call = jury.calls[0]
    assert call["credibility"].defence == 80  # 55 + 25 restored
    assert call["credibility"].defence_strikes == 1
    assert call["reinstated"] == {"D-2"}

    # build_counterfactual_record: unreachable / admitted IDs are never "reinstated"; cap at 100
    exhibits = _base_exhibits() + [_exhibit("P-9", Side.prosecution, BailiffStatus.INADMISSIBLE_UNREACHABLE)]
    active, ledger = build_counterfactual_record(
        exhibits, CredibilityLedger(defence=90, defence_strikes=2), [], ["D-2", "D-3", "P-9", "P-1", "D-2"]
    )
    assert [e.exhibit_id for e in active] == ["P-1", "P-2", "D-1", "D-2", "D-3"]
    assert ledger.defence == 100 and ledger.defence_strikes == 0


async def test_revote_stateless_fallback_when_store_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    jury = _ScriptedJury(lambda ids, cred: _ruling(VerdictLabel.SUPPORTED) if "P-1" not in ids else _ruling(VerdictLabel.REFUTED))
    svc = CounterfactualService(jury, TrialStore())  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "counterfactual_service", svc)

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        ok = await client.post(
            "/api/trial/re-vote",
            json={
                "trial_id": "tr_restarted_worker",
                "removed_exhibit_ids": ["P-1"],
                "claim_fallback": "Coffee reduces mortality by 30%",
                "exhibits_fallback": [e.model_dump(mode="json") for e in _base_exhibits()],
                "original_verdict_fallback": "REFUTED",
            },
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["verdict_flipped"] is True
        assert body["badges_awarded"] == {"P-1": "KEYSTONE_EVIDENCE"}
        assert body["meter_shift"] == round(body["new_ruling"]["final_meter_score"] - 50.0, 1)

        missing = await client.post("/api/trial/re-vote", json={"trial_id": "nope"})
        assert missing.status_code == 404
        missing_st = await client.post("/api/trial/stress-test", json={"trial_id": "nope"})
        assert missing_st.status_code == 404
        missing_get = await client.get("/api/trial/nope")
        assert missing_get.status_code == 404

    with pytest.raises(TrialNotFoundError):
        await svc.run_re_vote(ReVoteRequest(trial_id="nope"))


async def test_stress_test_fragile_vs_robust() -> None:
    original = aggregate_jury_votes([
        _vote("juror_1", VerdictLabel.REFUTED, 0.8, decisive=["P-1", "P-2"]),
        _vote("juror_2", VerdictLabel.REFUTED, 0.8, decisive=["P-1"]),
        _vote("juror_3", VerdictLabel.REFUTED, 0.8, decisive=["P-1"]),
    ])
    store = TrialStore()
    store.save(_stored("tr_fragile", original))

    fragile_jury = _ScriptedJury(lambda ids, cred: _ruling(VerdictLabel.REFUTED) if "P-1" in ids else _ruling(VerdictLabel.SUPPORTED))
    fragile = await CounterfactualService(fragile_jury, store).run_stress_test(  # type: ignore[arg-type]
        StressTestRequest(trial_id="tr_fragile", max_exhibits_to_test=4)
    )
    assert fragile.classification == FRAGILE_CLASSIFICATION
    assert fragile.keystone_exhibit_ids == ["P-1"]
    assert len(fragile.results) <= 4
    actions = [(r.exhibit_id, r.action) for r in fragile.results]
    assert actions[0] == ("P-1", "removed")  # most-cited first
    assert ("D-2", "reinstated") in actions and ("D-3", "reinstated") in actions  # -25 & -20 perjury strikes
    p1 = next(r for r in fragile.results if r.exhibit_id == "P-1")
    assert p1.badge == "KEYSTONE_EVIDENCE" and p1.new_verdict == VerdictLabel.SUPPORTED
    assert fragile.verdict_saving_objection_ids == []

    robust_jury = _ScriptedJury(lambda ids, cred: _ruling(VerdictLabel.REFUTED))
    robust = await CounterfactualService(robust_jury, store).run_stress_test(  # type: ignore[arg-type]
        StressTestRequest(trial_id="tr_fragile", max_exhibits_to_test=1)
    )
    assert robust.classification == ROBUST_CLASSIFICATION
    assert len(robust.results) == 1 and robust.keystone_exhibit_ids == []


# ---------------------------------------------------------------------------
# 4. End-to-end mocked SSE + verdict + stored trial lookup
# ---------------------------------------------------------------------------
class _FakeDiscovery:
    async def build_docket(self, query: str, extra_urls: list[str] | None = None) -> dict[str, SourceDocument]:
        return {
            "SRC-1": SourceDocument(
                source_id="SRC-1",
                url="https://cohort.example.org/coffee",
                title="Coffee Cohort Study",
                domain="cohort.example.org",
                cleaned_text="Drinking 3 to 4 cups of coffee daily was associated with a 14% lower risk of mortality. " * 3,
            )
        }


class _FakeLawyers:
    async def generate_opening_briefs(self, claim, docket, mode=TrialMode.claim):
        from backend.models import RawExhibitSubmission
        from backend.services.lawyers import OpeningBriefOutput

        sub = RawExhibitSubmission(argument="Arg.", quote="14% lower risk", source_id="SRC-1")
        return (OpeningBriefOutput(thesis="False.", exhibits=[sub]), OpeningBriefOutput(thesis="True.", exhibits=[sub]))

    async def generate_cross_exam(self, claim, docket, opening_exhibits, credibility, mode=TrialMode.claim):
        return None, None


class _FakeBailiff:
    async def verify_exhibits(self, submissions, docket):
        out = []
        for eid, side, rnd, sub in submissions:
            tier = BailiffStatus.ADMITTED if side == Side.prosecution else BailiffStatus.PERJURY_FABRICATED
            ex = _exhibit(eid, side, tier)
            out.append(ex.model_copy(update={"round": rnd}))
        return out


async def test_full_sse_stream_emits_juror_voted_and_verdict_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    store = TrialStore()
    fake_llm = _FakeJuryLLM({
        "juror_1": (VerdictLabel.REFUTED, 0.85, ["P-1"]),
        "juror_2": (VerdictLabel.REFUTED, 0.8, ["P-1"]),
        "juror_3": (VerdictLabel.REFUTED, 0.75, ["P-1"]),
    })
    jury = JuryService(llm_client=fake_llm)  # type: ignore[arg-type]

    monkeypatch.setattr(main_module, "trial_store", store)
    monkeypatch.setattr(
        main_module,
        "build_trial_runner",
        lambda: TrialRunner(
            discovery=_FakeDiscovery(),  # type: ignore[arg-type]
            lawyers=_FakeLawyers(),  # type: ignore[arg-type]
            bailiff=_FakeBailiff(),  # type: ignore[arg-type]
            jury_service=jury,
            trial_store=store,
        ),
    )

    transport = httpx.ASGITransport(app=main_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post("/api/trial/stream", json={"mode": "claim", "input_text": "Coffee cuts mortality 30%"})
        assert resp.status_code == 200
        frames = []
        for chunk in resp.text.strip().split("\n\n"):
            lines = chunk.splitlines()
            frames.append((lines[0][len("event: "):], json.loads(lines[1][len("data: "):])))
        names = [n for n, _ in frames]

        assert names.count("juror_voted") == 3
        assert names[-1] == "verdict_reached"
        assert names.index("verdict_reached") > max(i for i, n in enumerate(names) if n == "juror_voted")
        assert "objection_strike" in names and "exhibit_admitted" in names
        verdict = frames[-1][1]["data"]
        assert verdict["ruling"]["consensus"] == "UNANIMOUS"
        assert verdict["ruling"]["final_verdict"] == "REFUTED"
        assert verdict["credibility"]["defence"] == 75
        assert verdict["total_duration_ms"] >= 0
        # Struck D-1 never shown to jurors
        assert all('"D-1"' not in p for p in fake_llm.prompts)

        trial_id = frames[0][1]["trial_id"]
        got = await client.get(f"/api/trial/{trial_id}")
        assert got.status_code == 200
        stored = got.json()
        assert stored["ruling"]["final_verdict"] == "REFUTED"
        assert {e["exhibit_id"] for e in stored["exhibits"]} == {"P-1", "D-1"}
        assert stored["sources"][0]["char_count"] > 0 and "cleaned_text" not in stored["sources"][0]

        health = await client.get("/health")
        hjson = health.json()
        assert hjson["status"] == "ok"
        assert hjson["service"] == "perjury-backend"
        assert hjson["phase"] >= 3
        assert hjson["active_trials"] == 1
        assert set(hjson["keys_configured"]) == {"groq", "openrouter"}
        assert all(isinstance(v, bool) for v in hjson["keys_configured"].values())


# ---------------------------------------------------------------------------
# 5. Live integration (RUN_LIVE_TESTS=1)
# ---------------------------------------------------------------------------
@pytest.mark.live
@pytest.mark.skipif(not LIVE, reason="set RUN_LIVE_TESTS=1 to run the live Phase 3 trial + re-vote")
async def test_live_full_trial_and_revote() -> None:
    settings = Settings()
    llm = LLMClient(settings=settings)
    store = TrialStore()
    jury = JuryService(llm_client=llm)
    runner = TrialRunner(settings=settings, jury_service=jury, trial_store=store)
    trial_id = None
    ruling: dict[str, Any] | None = None
    try:
        async for evt in runner.run_trial_stream(
            TrialRequest(mode=TrialMode.claim, input_text="Drinking 4 cups of coffee a day reduces all-cause mortality by 30%")
        ):
            trial_id = evt.trial_id
            if evt.event == "juror_voted":
                v = evt.data["vote"]
                print(f"  {v['juror_id']}: {v['model_id']} -> {v['verdict']} ({v['confidence']})")
            elif evt.event == "verdict_reached":
                ruling = evt.data["ruling"]
                print(f"VERDICT: {ruling['consensus']} {ruling['final_verdict']} meter={ruling['final_meter_score']}")
        assert ruling is not None and trial_id is not None

        stored = store.get(trial_id)
        assert stored is not None and stored.ruling is not None
        cited = [eid for v in stored.ruling.votes for eid in v.decisive_exhibit_ids]
        top = max(set(cited), key=cited.count) if cited else next((e.exhibit_id for e in stored.exhibits if e.is_admitted), None)
        if top:
            resp = await CounterfactualService(jury, store).run_re_vote(
                ReVoteRequest(trial_id=trial_id, removed_exhibit_ids=[top])
            )
            fv = resp.new_ruling.final_verdict
            fv_str = fv.value if hasattr(fv, "value") else str(fv)
            print(f"RE-VOTE without {top}: {fv_str} flipped={resp.verdict_flipped} "
                  f"shift={resp.meter_shift} badges={resp.badges_awarded}")
    finally:
        await llm.aclose()
