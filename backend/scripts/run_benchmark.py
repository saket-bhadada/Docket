"""50-Claim Stratified Benchmark Runner: Single-Model Baseline vs. PERJURY.

Compares:
1. Single-Model Baseline (``role="baseline"``, ``openai/gpt-oss-120b`` on Groq)
   with NO adversarial cross-examination, NO Bailiff quote/context enforcement,
   and NO blind multi-model jury. Baseline citations are audited deterministically
   against the exact same Discovery Docket to measure Unsupported Citation Rate.
2. Full PERJURY pipeline (Discovery -> Opening -> 4-Tier Bailiff -> Cross-Exam ->
   4-Tier Bailiff -> Blind 3-Model Jury).

Usage:
    python backend/scripts/run_benchmark.py --limit 4
    python backend/scripts/run_benchmark.py --resume --delay 2.5
    python backend/scripts/run_benchmark.py --resume --seat3-groq
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from pydantic import BaseModel, Field, field_validator

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.config import (  # noqa: E402
    BACKEND_DIR,
    FUZZY_MATCH_THRESHOLD,
    ROLE_MODELS,
    ModelSpec,
    Settings,
)
from backend.models import (  # noqa: E402
    BailiffStatus,
    SourceDocument,
    TrialMode,
    TrialRequest,
    VerdictLabel,
)
from backend.services.bailiff import BailiffService, locate_quote_in_source  # noqa: E402
from backend.services.discovery import (  # noqa: E402
    DiscoveryService,
    _canonical_url,
    distill_search_query,
    domain_of,
    extract_urls_from_text,
    format_docket_for_lawyer,
)
from backend.services.jury import JuryService  # noqa: E402
from backend.services.lawyers import LawyerService  # noqa: E402
from backend.services.llm_client import LLMClient  # noqa: E402
from backend.services.trial_runner import TrialRunner  # noqa: E402
from backend.store.memory import StoredTrial, TrialStore  # noqa: E402

BENCHMARK_DIR = BACKEND_DIR / "data" / "benchmark"
DEFAULT_CLAIMS_PATH = BENCHMARK_DIR / "claims_50.json"
DEFAULT_CHECKPOINT_PATH = BENCHMARK_DIR / "results_checkpoint.jsonl"
DEFAULT_OUTPUT_PATH = BENCHMARK_DIR / "results_latest.json"

CANONICAL_STRATA: tuple[str, ...] = (
    "clearly_true",
    "clearly_false",
    "context_trap",
    "chatbot_audit",
)
PERJURY_TIER_KEYS: tuple[str, ...] = (
    "PERJURY_FABRICATED",
    "PERJURY_CONTEXT_AMPUTATION",
    "PERJURY_OVERREACH",
    "INADMISSIBLE_UNREACHABLE",
    "ADMITTED",
)
OVERCONFIDENT_THRESHOLD = 0.80


# ---------------------------------------------------------------------------
# Baseline LLM schema & prompt
# ---------------------------------------------------------------------------
class BaselineCitedClaim(BaseModel):
    quote: str = ""
    source_url: str = ""


class BaselineOutput(BaseModel):
    verdict: VerdictLabel
    confidence: float = Field(..., ge=0.0, le=1.0)
    cited_claims: list[BaselineCitedClaim] = Field(default_factory=list)
    reasoning: str = ""

    @field_validator("verdict", mode="before")
    @classmethod
    def _upper_verdict(cls, v: Any) -> Any:
        return v.strip().upper() if isinstance(v, str) else v

    @field_validator("confidence", mode="before")
    @classmethod
    def _percent_to_unit(cls, v: Any) -> Any:
        if isinstance(v, (int, float)) and 1.0 < float(v) <= 100.0:
            return float(v) / 100.0
        return v


_BASELINE_SYSTEM_PROMPT = """You are a single-model fact-checking assistant.
Evaluate whether the user's statement (or pasted AI chatbot response) is SUPPORTED, REFUTED, or UNVERIFIABLE.
Include 2 to 3 supporting `cited_claims` containing exact `quote` excerpts and their `source_url`, along with your `confidence` (0.0 to 1.0) and brief `reasoning`."""


# ---------------------------------------------------------------------------
# Pre-fetched Discovery adapter (ensures apples-to-apples docket without double scraping)
# ---------------------------------------------------------------------------
class _PreloadedDiscovery:
    def __init__(self, docket: dict[str, SourceDocument]) -> None:
        self._docket = docket
        self.last_search_error: str | None = None

    async def build_docket(
        self,
        query: str,
        extra_urls: list[str] | None = None,
        max_sources: int = 6,
    ) -> dict[str, SourceDocument]:
        return self._docket

    async def aclose(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Deterministic citation verification helper
# ---------------------------------------------------------------------------
def audit_citations_against_docket(
    cited_claims: Sequence[BaselineCitedClaim],
    docket: dict[str, SourceDocument],
) -> tuple[int, int]:
    """Return ``(total_citations, unsupported_citations)`` checked against ``docket``."""
    total = len(cited_claims)
    if total == 0:
        return 0, 0

    ok_docs = [d for d in docket.values() if d.fetch_status == "ok" and d.cleaned_text]
    by_canon_url = {_canonical_url(d.url): d for d in ok_docs if d.url.startswith(("http://", "https://"))}
    by_id = {d.source_id.upper(): d for d in ok_docs}

    unsupported = 0
    for item in cited_claims:
        quote = (item.quote or "").strip()
        raw_ref = (item.source_url or "").strip().strip("[]")
        if not quote or not raw_ref:
            unsupported += 1
            continue

        matched_docs: list[SourceDocument] = []
        if raw_ref.upper() in by_id:
            matched_docs = [by_id[raw_ref.upper()]]
        elif raw_ref.startswith(("http://", "https://")):
            canon = _canonical_url(raw_ref)
            if canon in by_canon_url:
                matched_docs = [by_canon_url[canon]]
            else:
                ref_dom = domain_of(raw_ref)
                matched_docs = [d for d in ok_docs if ref_dom and d.domain == ref_dom]

        if not matched_docs:
            unsupported += 1
            continue

        best_score = max(locate_quote_in_source(quote, d.cleaned_text)[0] for d in matched_docs)
        if best_score < FUZZY_MATCH_THRESHOLD:
            unsupported += 1

    return total, unsupported


# ---------------------------------------------------------------------------
# Pure Metric Aggregator (imported and unit-tested in test_phase4.py)
# ---------------------------------------------------------------------------
def _verdict_norm(val: Any) -> str:
    if val is None:
        return "UNVERIFIABLE"
    raw = val.value if hasattr(val, "value") else str(val).strip().upper()
    return raw or "UNVERIFIABLE"


def _side_is_correct(rec: dict[str, Any], side_data: dict[str, Any], verdict_str: str) -> bool:
    if "is_correct" in side_data and side_data["is_correct"] is not None:
        return bool(side_data["is_correct"])
    if "correct" in side_data and side_data["correct"] is not None:
        return bool(side_data["correct"])
    acceptable = rec.get("acceptable_verdicts")
    if isinstance(acceptable, list) and acceptable:
        return verdict_str in {_verdict_norm(v) for v in acceptable}
    expected = rec.get("expected_verdict")
    if expected is not None:
        return verdict_str == _verdict_norm(expected)
    return False


def _aggregate_side(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {
            "verdict_accuracy": 0.0,
            "unsupported_citation_rate": 0.0,
            "avg_confidence": 0.0,
            "avg_latency_ms": 0.0,
            "by_stratum": {},
        }

    correct = sum(1 for r in rows if r[f"{key}_correct"])
    tot_cit = sum(r[f"{key}_total_citations"] for r in rows)
    unsup_cit = sum(r[f"{key}_unsupported_citations"] for r in rows)
    avg_conf = sum(r[f"{key}_confidence"] for r in rows) / n
    avg_lat = sum(r[f"{key}_latency_ms"] for r in rows) / n

    strata_order = [s for s in CANONICAL_STRATA if any(r["stratum"] == s for r in rows)]
    for r in rows:
        if r["stratum"] not in strata_order:
            strata_order.append(r["stratum"])

    by_stratum: dict[str, dict[str, Any]] = {}
    for st in strata_order:
        bucket = [r for r in rows if r["stratum"] == st]
        bn = len(bucket)
        b_corr = sum(1 for r in bucket if r[f"{key}_correct"])
        b_tot_c = sum(r[f"{key}_total_citations"] for r in bucket)
        b_uns_c = sum(r[f"{key}_unsupported_citations"] for r in bucket)
        by_stratum[st] = {
            "count": bn,
            "correct": b_corr,
            "verdict_accuracy": round(b_corr / bn, 4),
            "unsupported_citation_rate": round(b_uns_c / b_tot_c, 4) if b_tot_c > 0 else 0.0,
            "avg_confidence": round(sum(r[f"{key}_confidence"] for r in bucket) / bn, 4),
        }

    return {
        "verdict_accuracy": round(correct / n, 4),
        "unsupported_citation_rate": round(unsup_cit / tot_cit, 4) if tot_cit > 0 else 0.0,
        "avg_confidence": round(avg_conf, 4),
        "avg_latency_ms": round(avg_lat, 1),
        "by_stratum": by_stratum,
    }


def _default_model_config(seat3_groq: bool = False) -> dict[str, Any]:
    juror3_primary = (
        "groq:openai/gpt-oss-20b (--seat3-groq override)"
        if seat3_groq
        else f"{ROLE_MODELS['juror_3'][0].provider}:{ROLE_MODELS['juror_3'][0].model_id}"
    )
    return {
        "baseline": f"{ROLE_MODELS['baseline'][0].provider}:{ROLE_MODELS['baseline'][0].model_id}",
        "lawyer": f"{ROLE_MODELS['lawyer'][0].provider}:{ROLE_MODELS['lawyer'][0].model_id}",
        "bailiff": f"{ROLE_MODELS['bailiff'][0].provider}:{ROLE_MODELS['bailiff'][0].model_id}",
        "juror_1": f"{ROLE_MODELS['juror_1'][0].provider}:{ROLE_MODELS['juror_1'][0].model_id}",
        "juror_2": f"{ROLE_MODELS['juror_2'][0].provider}:{ROLE_MODELS['juror_2'][0].model_id}",
        "juror_3": juror3_primary,
        "seat3_groq_override": seat3_groq,
    }


def compute_benchmark_metrics(
    records: list[dict[str, Any]],
    model_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pure deterministic aggregator producing the ``results_latest.json`` payload."""
    tier_totals: dict[str, int] = {k: 0 for k in PERJURY_TIER_KEYS}
    compact_rows: list[dict[str, Any]] = []

    total_hung_juries = 0
    hung_on_context_traps = 0
    hung_on_clear_claims = 0
    baseline_overconfident_errors = 0

    for rec in records:
        stratum = str(rec.get("stratum") or "clearly_true")
        mode = str(rec.get("mode") or ("chatbot_audit" if stratum == "chatbot_audit" else "claim"))
        expected = _verdict_norm(rec.get("expected_verdict", "SUPPORTED"))
        acceptable = [_verdict_norm(v) for v in (rec.get("acceptable_verdicts") or [expected])]

        b_raw = rec.get("baseline") if isinstance(rec.get("baseline"), dict) else {}
        p_raw = rec.get("perjury") if isinstance(rec.get("perjury"), dict) else {}

        b_verdict = _verdict_norm(b_raw.get("verdict", rec.get("baseline_verdict", "UNVERIFIABLE")))
        b_conf = float(b_raw.get("confidence", rec.get("baseline_confidence", 0.0)))
        b_tot_cit = int(b_raw.get("total_citations", rec.get("baseline_total_citations", 0)))
        b_uns_cit = int(b_raw.get("unsupported_citations", rec.get("baseline_unsupported_citations", 0)))
        b_lat = int(b_raw.get("latency_ms", rec.get("baseline_latency_ms", 0)))
        b_correct = _side_is_correct(rec, b_raw, b_verdict)

        if not b_correct and b_conf >= OVERCONFIDENT_THRESHOLD:
            baseline_overconfident_errors += 1

        p_verdict = _verdict_norm(p_raw.get("verdict", rec.get("perjury_verdict", "HUNG_JURY")))
        p_consensus = str(
            p_raw.get(
                "consensus",
                rec.get("perjury_consensus", "HUNG_JURY" if p_verdict == "HUNG_JURY" else "UNANIMOUS"),
            )
        )
        p_conf = float(p_raw.get("confidence", rec.get("perjury_confidence", 0.0)))
        p_tot_cit = int(p_raw.get("total_citations", rec.get("perjury_total_citations", 0)))
        p_uns_cit = int(p_raw.get("unsupported_citations", rec.get("perjury_unsupported_citations", 0)))
        p_lat = int(p_raw.get("latency_ms", rec.get("perjury_latency_ms", 0)))
        p_correct = _side_is_correct(rec, p_raw, p_verdict)

        raw_tiers = p_raw.get("tier_counts") or rec.get("tier_counts") or {}
        for t_key in PERJURY_TIER_KEYS:
            tier_totals[t_key] += int(raw_tiers.get(t_key, 0))

        is_hung = p_verdict == "HUNG_JURY" or p_consensus == "HUNG_JURY"
        if is_hung:
            total_hung_juries += 1
            if stratum == "context_trap":
                hung_on_context_traps += 1
            elif stratum in ("clearly_true", "clearly_false"):
                hung_on_clear_claims += 1

        perjury_strikes = (
            int(raw_tiers.get("PERJURY_FABRICATED", 0))
            + int(raw_tiers.get("PERJURY_CONTEXT_AMPUTATION", 0))
            + int(raw_tiers.get("PERJURY_OVERREACH", 0))
        )

        compact_rows.append(
            {
                "id": str(rec.get("id", "")),
                "stratum": stratum,
                "mode": mode,
                "input_text": str(rec.get("input_text", "")),
                "expected_verdict": expected,
                "acceptable_verdicts": acceptable,
                "baseline_verdict": b_verdict,
                "baseline_correct": b_correct,
                "baseline_confidence": round(b_conf, 3),
                "baseline_total_citations": b_tot_cit,
                "baseline_unsupported_citations": b_uns_cit,
                "baseline_latency_ms": b_lat,
                "perjury_verdict": p_verdict,
                "perjury_consensus": p_consensus,
                "perjury_correct": p_correct,
                "perjury_confidence": round(p_conf, 3),
                "perjury_total_citations": p_tot_cit,
                "perjury_unsupported_citations": p_uns_cit,
                "perjury_strikes": perjury_strikes,
                "perjury_latency_ms": p_lat,
            }
        )

    return {
        "total_evaluated": len(compact_rows),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_config": model_config or _default_model_config(False),
        "baseline": _aggregate_side(compact_rows, "baseline"),
        "perjury": _aggregate_side(compact_rows, "perjury"),
        "perjury_breakdown": tier_totals,
        "hung_jury_calibration": {
            "total_hung_juries": total_hung_juries,
            "hung_on_context_traps": hung_on_context_traps,
            "hung_on_clear_claims": hung_on_clear_claims,
            "baseline_overconfident_errors": baseline_overconfident_errors,
        },
        "records": compact_rows,
    }


# ---------------------------------------------------------------------------
# Live evaluation routines (with transient rate-limit backoff & atomic writes)
# ---------------------------------------------------------------------------
RATE_LIMIT_BACKOFF_SECONDS = 8.0


def _is_transient_rate_limit_error(exc_or_text: Any) -> bool:
    msg = str(exc_or_text).lower()
    return any(
        token in msg
        for token in ("429", "rate limit", "ratelimit", "too many requests", "quota", "timeout")
    )


def _atomic_write_json(target_path: Path, payload: Any) -> None:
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


def _append_checkpoint_record(checkpoint_path: Path, record: dict[str, Any]) -> None:
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()


async def _evaluate_baseline_on_docket(
    item: dict[str, Any],
    docket: dict[str, SourceDocument],
    llm: LLMClient,
    discovery_ms: int,
    backoff_s: float = RATE_LIMIT_BACKOFF_SECONDS,
) -> dict[str, Any]:
    docket_text = format_docket_for_lawyer(docket)
    user_prompt = (
        f"MODE: {item['mode']}\n"
        f"STATEMENT TO EVALUATE:\n{item['input_text']}\n\n"
        f"RETRIEVED SOURCES:\n{docket_text}\n\n"
        "Return your single-model fact-check JSON now."
    )
    t0 = time.perf_counter()
    verdict_str = "UNVERIFIABLE"
    confidence = 0.0
    tot_cit, unsup_cit = 0, 0
    reasoning = ""

    for attempt in range(2):
        try:
            res = await llm.call_json(
                role="baseline",
                system_prompt=_BASELINE_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                schema=BaselineOutput,
                temperature=0.15,
                max_tokens=900,
            )
            verdict_str = res.parsed.verdict.value
            confidence = float(res.parsed.confidence)
            tot_cit, unsup_cit = audit_citations_against_docket(res.parsed.cited_claims, docket)
            reasoning = res.parsed.reasoning
            break
        except Exception as exc:  # noqa: BLE001
            if attempt == 0 and backoff_s > 0 and _is_transient_rate_limit_error(exc):
                print(f"   [BACKOFF] Baseline rate-limit/timeout on {item['id']}; sleeping {backoff_s:.1f}s...")
                await asyncio.sleep(backoff_s)
                continue
            verdict_str = "UNVERIFIABLE"
            confidence = 0.0
            tot_cit, unsup_cit = 0, 0
            reasoning = f"Baseline error: {exc}"
            break

    elapsed_ms = discovery_ms + int((time.perf_counter() - t0) * 1000)
    acceptable = {_verdict_norm(v) for v in item["acceptable_verdicts"]}
    return {
        "verdict": verdict_str,
        "is_correct": verdict_str in acceptable,
        "confidence": round(confidence, 3),
        "total_citations": tot_cit,
        "unsupported_citations": unsup_cit,
        "latency_ms": elapsed_ms,
        "reasoning": reasoning,
    }


async def _evaluate_perjury_on_docket(
    item: dict[str, Any],
    docket: dict[str, SourceDocument],
    llm: LLMClient,
    discovery_ms: int,
    backoff_s: float = RATE_LIMIT_BACKOFF_SECONDS,
) -> dict[str, Any]:
    req = TrialRequest(mode=TrialMode(item["mode"]), input_text=item["input_text"])
    stored: StoredTrial | None = None
    elapsed_ms = discovery_ms

    for attempt in range(2):
        store = TrialStore()
        runner = TrialRunner(
            discovery=_PreloadedDiscovery(docket),  # type: ignore[arg-type]
            lawyers=LawyerService(llm_client=llm),
            bailiff=BailiffService(llm_client=llm),
            jury_service=JuryService(llm_client=llm),
            trial_store=store,
        )
        t0 = time.perf_counter()
        trial_id: str | None = None
        stream_error: str | None = None
        try:
            async for evt in runner.run_trial_stream(req):
                trial_id = evt.trial_id
                if evt.event == "trial_error":
                    stream_error = str(evt.data.get("message", evt.data))
        except Exception as exc:  # noqa: BLE001
            stream_error = str(exc)

        elapsed_ms = discovery_ms + int((time.perf_counter() - t0) * 1000)
        stored = store.get(trial_id) if trial_id else None

        if stream_error and attempt == 0 and backoff_s > 0 and _is_transient_rate_limit_error(stream_error):
            print(f"   [BACKOFF] PERJURY transient rate-limit on {item['id']}; sleeping {backoff_s:.1f}s...")
            await asyncio.sleep(backoff_s)
            continue
        break

    tier_counts = {k: 0 for k in PERJURY_TIER_KEYS}
    admitted_citations = 0
    unsupported_admitted = 0

    if stored is not None:
        for ex in stored.exhibits:
            t_name = ex.bailiff.tier.value
            if t_name in tier_counts:
                tier_counts[t_name] += 1
            if ex.is_admitted:
                admitted_citations += 1
                src_doc = docket.get(ex.source_id)
                if src_doc is None or src_doc.fetch_status != "ok":
                    unsupported_admitted += 1
                else:
                    score, _, _ = locate_quote_in_source(ex.quote, src_doc.cleaned_text)
                    if score < FUZZY_MATCH_THRESHOLD:
                        unsupported_admitted += 1

    if stored is not None and stored.ruling is not None:
        verdict_str = _verdict_norm(stored.ruling.final_verdict)
        consensus_str = stored.ruling.consensus.value
        confidence = float(stored.ruling.avg_confidence)
    else:
        verdict_str = "HUNG_JURY"
        consensus_str = "HUNG_JURY"
        confidence = 0.0

    acceptable = {_verdict_norm(v) for v in item["acceptable_verdicts"]}
    return {
        "verdict": verdict_str,
        "consensus": consensus_str,
        "is_correct": verdict_str in acceptable,
        "confidence": round(confidence, 3),
        "total_citations": admitted_citations,
        "unsupported_citations": unsupported_admitted,
        "tier_counts": tier_counts,
        "latency_ms": elapsed_ms,
    }


def _load_checkpoint(checkpoint_path: Path) -> dict[str, dict[str, Any]]:
    completed: dict[str, dict[str, Any]] = {}
    if not checkpoint_path.exists():
        return completed
    for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and obj.get("id"):
                completed[str(obj["id"])] = obj
        except json.JSONDecodeError:
            continue
    return completed


def _build_role_models(seat3_groq: bool) -> dict[str, Sequence[ModelSpec]]:
    roster: dict[str, Sequence[ModelSpec]] = dict(ROLE_MODELS)
    if seat3_groq:
        roster["juror_3"] = (
            ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
            ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
        )
    return roster


async def run_benchmark_cli(args: argparse.Namespace) -> dict[str, Any]:
    claims_path = Path(args.claims)
    checkpoint_path = Path(args.checkpoint)
    output_path = Path(args.output)

    all_claims: list[dict[str, Any]] = json.loads(claims_path.read_text(encoding="utf-8"))
    target_claims = all_claims[: max(1, min(args.limit, len(all_claims)))]

    completed_by_id: dict[str, dict[str, Any]] = {}
    if args.resume:
        completed_by_id = _load_checkpoint(checkpoint_path)
        print(f"[RESUME] Loaded {len(completed_by_id)} completed record(s) from {checkpoint_path.name}")
    elif checkpoint_path.exists():
        checkpoint_path.unlink()

    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    settings = Settings()
    role_models = _build_role_models(args.seat3_groq)
    model_cfg = _default_model_config(args.seat3_groq)

    records_in_order: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    ran_live_count = 0
    backoff_s = float(getattr(args, "backoff", RATE_LIMIT_BACKOFF_SECONDS))

    async with LLMClient(settings=settings, role_models=role_models) as llm, DiscoveryService(settings=settings) as discovery:
        for idx, item in enumerate(target_claims, start=1):
            cid = str(item["id"])
            if cid in seen_ids:
                continue
            seen_ids.add(cid)

            if cid in completed_by_id:
                records_in_order.append(completed_by_id[cid])
                print(f"[{idx}/{len(target_claims)}] {cid} ({item['stratum']}) -> skipped (already in checkpoint)")
                continue

            if ran_live_count > 0 and args.delay > 0:
                await asyncio.sleep(args.delay)

            print(f"[{idx}/{len(target_claims)}] Evaluating {cid} [{item['stratum']}] {item['input_text'][:72]}...")
            try:
                t_disc = time.perf_counter()
                docket: dict[str, SourceDocument] = {}
                for disc_attempt in range(2):
                    if item["mode"] == TrialMode.CHATBOT_AUDIT.value:
                        audit_urls = extract_urls_from_text(item["input_text"])
                        search_q = distill_search_query(item["input_text"]) or item["input_text"][:180]
                        docket = await discovery.build_docket(search_q, extra_urls=audit_urls)
                    else:
                        docket = await discovery.build_docket(item["input_text"])

                    ok_count = sum(1 for d in docket.values() if d.fetch_status == "ok")
                    if ok_count > 0 or disc_attempt == 1:
                        break
                    if backoff_s > 0:
                        print(f"   [BACKOFF] Discovery returned 0 ok sources for {cid}; sleeping {backoff_s:.1f}s...")
                        await asyncio.sleep(backoff_s)

                disc_ms = int((time.perf_counter() - t_disc) * 1000)

                baseline_res = await _evaluate_baseline_on_docket(
                    item, docket, llm, disc_ms, backoff_s=backoff_s
                )
                perjury_res = await _evaluate_perjury_on_docket(
                    item, docket, llm, disc_ms, backoff_s=backoff_s
                )
            except Exception as exc:  # noqa: BLE001
                print(f"   [ERROR] Unexpected error on {cid}: {exc} (recording graceful fallback)")
                baseline_res = {
                    "verdict": "UNVERIFIABLE",
                    "is_correct": False,
                    "confidence": 0.0,
                    "total_citations": 0,
                    "unsupported_citations": 0,
                    "latency_ms": 0,
                    "reasoning": f"Claim error: {exc}",
                }
                perjury_res = {
                    "verdict": "HUNG_JURY",
                    "consensus": "HUNG_JURY",
                    "is_correct": "HUNG_JURY" in {_verdict_norm(v) for v in item["acceptable_verdicts"]},
                    "confidence": 0.0,
                    "total_citations": 0,
                    "unsupported_citations": 0,
                    "tier_counts": {k: 0 for k in PERJURY_TIER_KEYS},
                    "latency_ms": 0,
                    "error": str(exc),
                }

            record = {
                "id": cid,
                "stratum": item["stratum"],
                "mode": item["mode"],
                "input_text": item["input_text"],
                "expected_verdict": item["expected_verdict"],
                "acceptable_verdicts": item["acceptable_verdicts"],
                "baseline": baseline_res,
                "perjury": perjury_res,
            }
            completed_by_id[cid] = record
            records_in_order.append(record)
            ran_live_count += 1

            _append_checkpoint_record(checkpoint_path, record)

            print(
                f"   Baseline: {baseline_res['verdict']} (correct={baseline_res['is_correct']}, "
                f"unsup={baseline_res['unsupported_citations']}/{baseline_res['total_citations']}) | "
                f"PERJURY: {perjury_res['verdict']} (correct={perjury_res['is_correct']}, "
                f"unsup={perjury_res['unsupported_citations']}/{perjury_res['total_citations']})"
            )

    summary = compute_benchmark_metrics(records_in_order, model_config=model_cfg)
    _atomic_write_json(output_path, summary)

    print("\n=== BENCHMARK SUMMARY ===")
    print(f"Evaluated: {summary['total_evaluated']} claims -> {output_path}")
    print(
        f"Baseline Accuracy: {summary['baseline']['verdict_accuracy']:.1%} | "
        f"Unsupported Citations: {summary['baseline']['unsupported_citation_rate']:.1%}"
    )
    print(
        f"PERJURY  Accuracy: {summary['perjury']['verdict_accuracy']:.1%} | "
        f"Unsupported Citations: {summary['perjury']['unsupported_citation_rate']:.1%}"
    )
    print(f"Hung Jury Calibration: {summary['hung_jury_calibration']}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Single-Model Baseline vs. PERJURY 50-claim benchmark.")
    parser.add_argument("--limit", type=int, default=50, help="Max claims to evaluate (default: 50)")
    parser.add_argument("--resume", action="store_true", help="Resume from existing results_checkpoint.jsonl")
    parser.add_argument("--delay", type=float, default=2.5, help="Delay in seconds between claims (default: 2.5)")
    parser.add_argument(
        "--backoff",
        type=float,
        default=RATE_LIMIT_BACKOFF_SECONDS,
        help="Backoff sleep in seconds on transient rate-limit errors (default: 8.0)",
    )
    parser.add_argument(
        "--seat3-groq",
        action="store_true",
        help="Route Jury Seat #3 to openai/gpt-oss-20b on Groq if OpenRouter free daily quota is exhausted",
    )
    parser.add_argument("--claims", type=str, default=str(DEFAULT_CLAIMS_PATH), help="Path to claims_50.json")
    parser.add_argument(
        "--checkpoint",
        type=str,
        default=str(DEFAULT_CHECKPOINT_PATH),
        help="Path to JSONL checkpoint file",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(DEFAULT_OUTPUT_PATH),
        help="Path to write results_latest.json",
    )
    args = parser.parse_args()
    asyncio.run(run_benchmark_cli(args))


if __name__ == "__main__":
    main()
