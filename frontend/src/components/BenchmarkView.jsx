import React, { useCallback, useEffect, useState } from "react";
import {
  AlertOctagon,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  HelpCircle,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import { fetchBenchmark } from "../api/client.js";

const STRATA_META = [
  {
    key: "clearly_true",
    label: "Clearly True",
    shortLabel: "Clearly True",
    defaultCount: 15,
  },
  {
    key: "clearly_false",
    label: "Clearly False",
    shortLabel: "Clearly False",
    defaultCount: 15,
  },
  {
    key: "context_trap",
    label: "Context / Cherry-Pick Traps",
    shortLabel: "Context Trap",
    defaultCount: 10,
  },
  {
    key: "chatbot_audit",
    label: "Chatbot Audit",
    shortLabel: "Chatbot Audit",
    defaultCount: 10,
  },
];

const STRATA_BY_KEY = Object.fromEntries(STRATA_META.map((s) => [s.key, s]));

const TIER_SEGMENTS = [
  {
    key: "PERJURY_FABRICATED",
    label: "FABRICATED",
    barCls: "bg-red-500",
    dotCls: "bg-red-500",
    textCls: "text-red-300",
  },
  {
    key: "PERJURY_CONTEXT_AMPUTATION",
    label: "CONTEXT AMPUTATION",
    barCls: "bg-red-400/80",
    dotCls: "bg-red-400",
    textCls: "text-red-200",
  },
  {
    key: "PERJURY_OVERREACH",
    label: "OVERREACH",
    barCls: "bg-amber-400",
    dotCls: "bg-amber-400",
    textCls: "text-amber-200",
  },
  {
    key: "INADMISSIBLE_UNREACHABLE",
    label: "UNREACHABLE",
    barCls: "bg-zinc-600",
    dotCls: "bg-zinc-500",
    textCls: "text-zinc-400",
  },
  {
    key: "ADMITTED",
    label: "ADMITTED",
    barCls: "bg-emerald-500",
    dotCls: "bg-emerald-400",
    textCls: "text-emerald-300",
  },
];

function pct(rate) {
  return `${(Number(rate || 0) * 100).toFixed(1)}%`;
}

function signedDeltaPct(deltaRate, invertGood = false) {
  const pts = Number(deltaRate || 0) * 100;
  const sign = pts > 0 ? "+" : "";
  const isImprovement = invertGood ? pts <= 0 : pts >= 0;
  return {
    text: `${sign}${pts.toFixed(1)}%`,
    cls: isImprovement
      ? "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300"
      : "border border-red-500/35 bg-red-500/10 text-red-300",
  };
}

function verdictPillCls(verdict) {
  if (verdict === "SUPPORTED") {
    return "border border-emerald-500/30 bg-emerald-500/10 text-emerald-300";
  }
  if (verdict === "REFUTED") {
    return "border border-red-500/30 bg-red-500/10 text-red-300";
  }
  return "border border-amber-500/30 bg-amber-500/10 text-amber-200";
}

export default function BenchmarkView({ onTryInCourtroom, onBackToCourtroom }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeStratum, setActiveStratum] = useState("all");

  const loadBenchmark = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetchBenchmark();
      setData(resp);
    } catch (err) {
      setError(err?.message || "Unable to load benchmark endpoint.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadBenchmark();
  }, [loadBenchmark]);

  if (loading) {
    return (
      <section className="vesper-glass rounded-2xl p-12 text-center shadow-glass-card">
        <Loader2 className="mx-auto h-6 w-6 animate-spin text-white" />
        <p className="mt-3 font-mono text-xs uppercase tracking-widest text-zinc-500">
          Loading 50-Claim Stratified Benchmark...
        </p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="vesper-glass mx-auto my-8 max-w-2xl rounded-2xl p-8 text-center shadow-glass-card">
        <AlertTriangle className="mx-auto h-7 w-7 text-red-400" />
        <h2 className="mt-3 text-xl font-medium text-white">
          Benchmark Endpoint Unreachable
        </h2>
        <p className="mt-1.5 text-xs text-zinc-400">{error}</p>
        <div className="mt-6 flex justify-center gap-2.5">
          <button
            type="button"
            onClick={loadBenchmark}
            className="inline-flex items-center gap-1.5 rounded-[10px] bg-white px-4 py-2 text-xs font-medium text-[#050507] transition hover:bg-zinc-200"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retry
          </button>
          {onBackToCourtroom ? (
            <button
              type="button"
              onClick={onBackToCourtroom}
              className="rounded-[10px] border border-white/15 bg-white/[0.04] px-4 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/30"
            >
              Return to Courtroom
            </button>
          ) : null}
        </div>
      </section>
    );
  }

  // -------------------------------------------------------------------------
  // 1. Pending State (`status === "pending"`) — Zero fabricated numbers!
  // -------------------------------------------------------------------------
  if (!data || data.status !== "ready") {
    const counts = data?.stratum_counts || {};
    const totalClaims =
      data?.claims_count ||
      Object.values(counts).reduce((acc, n) => acc + Number(n || 0), 0) ||
      50;

    return (
      <section className="vesper-glass space-y-6 rounded-2xl p-6 shadow-glass-card sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-white/[0.08] pb-5">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-2xl font-medium tracking-tight text-white sm:text-3xl">
                50-Claim{" "}
                <span className="font-serif italic font-normal text-zinc-300">
                  Stratified
                </span>{" "}
                Benchmark
              </h2>
              <span className="rounded-full border border-white/15 bg-white/[0.05] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-zinc-300">
                Pending Run · {totalClaims} Claims Ready
              </span>
            </div>
            <p className="mt-1.5 max-w-2xl text-xs leading-relaxed text-zinc-400">
              Evaluates a Single-Model Baseline (no cross-exam, no Bailiff quote
              verification, no multi-model jury) against the full PERJURY
              courtroom pipeline on shared Discovery Dockets.
            </p>
          </div>

          <button
            type="button"
            onClick={loadBenchmark}
            className="inline-flex items-center gap-1.5 rounded-[10px] border border-white/15 bg-white/[0.04] px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/30 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Check Results
          </button>
        </div>

        {/* 4 Strata Breakdown Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {STRATA_META.map((st, idx) => {
            const count = counts[st.key] ?? st.defaultCount;
            return (
              <div
                key={st.key}
                className="rounded-2xl border border-white/[0.08] bg-[#0a0a0e]/85 p-4"
              >
                <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                  0{idx + 1} · {st.shortLabel}
                </span>
                <div className="mt-3 text-3xl font-medium tracking-tight text-white">
                  {count}
                  <span className="ml-1.5 font-mono text-xs font-normal text-zinc-500">
                    claims
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-zinc-400">{st.label}</p>
              </div>
            );
          })}
        </div>

        {/* CLI Instructions Card */}
        <div className="rounded-2xl border border-white/10 bg-[#08080b] p-5">
          <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-widest text-zinc-300">
            <Terminal className="h-3.5 w-3.5 text-zinc-400" />
            Generate Evaluation Artifact (`results_latest.json`)
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
            No synthetic or placeholder numbers are rendered prior to execution.
            Run the resumable benchmark harness from the repository root:
          </p>
          <pre className="mt-3 overflow-x-auto rounded-xl border border-white/[0.08] bg-[#050507] p-3.5 font-mono text-xs text-white">
            python backend/scripts/run_benchmark.py --resume
          </pre>
        </div>
      </section>
    );
  }

  // -------------------------------------------------------------------------
  // 2. Ready State (`status === "ready"`)
  // -------------------------------------------------------------------------
  const baseline = data.baseline || {};
  const perjury = data.perjury || {};
  const breakdown = data.perjury_breakdown || {};
  const calibration = data.hung_jury_calibration || {};
  const records = Array.isArray(data.records) ? data.records : [];

  const accDelta = signedDeltaPct(
    Number(perjury.verdict_accuracy || 0) -
      Number(baseline.verdict_accuracy || 0),
    false
  );
  const unsupDelta = signedDeltaPct(
    Number(perjury.unsupported_citation_rate || 0) -
      Number(baseline.unsupported_citation_rate || 0),
    true
  );

  const totalPerjuryCatches =
    Number(breakdown.PERJURY_FABRICATED || 0) +
    Number(breakdown.PERJURY_CONTEXT_AMPUTATION || 0) +
    Number(breakdown.PERJURY_OVERREACH || 0);

  const totalExhibitsAudited = TIER_SEGMENTS.reduce(
    (sum, seg) => sum + Number(breakdown[seg.key] || 0),
    0
  );

  const filteredRecords =
    activeStratum === "all"
      ? records
      : records.filter((r) => r.stratum === activeStratum);

  return (
    <section
      aria-label="50-Claim Stratified Benchmark Evaluation"
      className="space-y-5"
    >
      {/* Top Benchmark Title Strip */}
      <div className="vesper-glass flex flex-wrap items-center justify-between gap-4 rounded-2xl p-5 shadow-glass-card">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-xl font-medium tracking-tight text-white sm:text-2xl">
              50-Claim{" "}
              <span className="font-serif italic font-normal text-zinc-300">
                Stratified
              </span>{" "}
              Benchmark
            </h2>
            <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-[10px] uppercase text-emerald-300">
              {data.total_evaluated || records.length} Evaluated
            </span>
          </div>
          <p className="mt-1 text-xs text-zinc-400">
            Single-Model Baseline vs. PERJURY on shared primary-source Discovery
            Dockets.
          </p>
        </div>

        <button
          type="button"
          onClick={loadBenchmark}
          className="inline-flex items-center gap-1.5 rounded-[10px] border border-white/15 bg-white/[0.04] px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/30 hover:text-white"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {/* 4 Headline KPI Comparison Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {/* KPI 1 */}
        <div className="vesper-glass rounded-2xl p-5">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              Verdict Accuracy
            </span>
            <span
              className={`rounded px-2 py-0.5 font-mono text-[10px] font-medium ${accDelta.cls}`}
            >
              {accDelta.text}
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-3">
            <div>
              <div className="font-mono text-[10px] uppercase text-zinc-400">
                PERJURY
              </div>
              <div className="text-3xl font-medium tracking-tight text-white">
                {pct(perjury.verdict_accuracy)}
              </div>
            </div>
            <span className="text-zinc-600">/</span>
            <div>
              <div className="font-mono text-[10px] uppercase text-zinc-600">
                Baseline
              </div>
              <div className="font-mono text-lg text-zinc-400">
                {pct(baseline.verdict_accuracy)}
              </div>
            </div>
          </div>
        </div>

        {/* KPI 2 */}
        <div className="vesper-glass rounded-2xl p-5">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              Unsupported Citations
            </span>
            <span
              className={`rounded px-2 py-0.5 font-mono text-[10px] font-medium ${unsupDelta.cls}`}
            >
              {unsupDelta.text}
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-3">
            <div>
              <div className="font-mono text-[10px] uppercase text-zinc-400">
                PERJURY
              </div>
              <div className="text-3xl font-medium tracking-tight text-white">
                {pct(perjury.unsupported_citation_rate)}
              </div>
            </div>
            <span className="text-zinc-600">/</span>
            <div>
              <div className="font-mono text-[10px] uppercase text-zinc-600">
                Baseline
              </div>
              <div className="font-mono text-lg text-red-300">
                {pct(baseline.unsupported_citation_rate)}
              </div>
            </div>
          </div>
        </div>

        {/* KPI 3 */}
        <div className="vesper-glass rounded-2xl p-5">
          <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
            Perjury Catches Total
          </span>
          <div className="mt-3 text-3xl font-medium tracking-tight text-white">
            {totalPerjuryCatches}
          </div>
          <p className="mt-1.5 font-mono text-[10px] text-zinc-500">
            {breakdown.PERJURY_FABRICATED || 0} Fabricated ·{" "}
            {breakdown.PERJURY_CONTEXT_AMPUTATION || 0} Amputation ·{" "}
            {breakdown.PERJURY_OVERREACH || 0} Overreach
          </p>
        </div>

        {/* KPI 4 */}
        <div className="vesper-glass rounded-2xl p-5">
          <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
            Hung Jury Calibration
          </span>
          <div className="mt-3 flex items-baseline gap-3">
            <div>
              <div className="font-mono text-[10px] uppercase text-red-300">
                Baseline ≥80% Errors
              </div>
              <div className="text-3xl font-medium tracking-tight text-red-300">
                {calibration.baseline_overconfident_errors ?? 0}
              </div>
            </div>
            <span className="text-zinc-600">/</span>
            <div>
              <div className="font-mono text-[10px] uppercase text-zinc-400">
                Trap Abstentions
              </div>
              <div className="font-mono text-lg text-white">
                {calibration.hung_on_context_traps ?? 0} (
                {calibration.total_hung_juries ?? 0})
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Stratified Accuracy Bars + 4-Tier Perjury Breakdown */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="vesper-glass rounded-2xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-medium text-white">
              Stratified{" "}
              <span className="font-serif text-lg italic font-normal text-zinc-300">
                Accuracy
              </span>
            </h3>
            <div className="flex items-center gap-3 font-mono text-[10px]">
              <span className="inline-flex items-center gap-1.5 text-zinc-500">
                <span className="h-2 w-2 rounded-sm bg-zinc-600" />
                Baseline
              </span>
              <span className="inline-flex items-center gap-1.5 text-white">
                <span className="h-2 w-2 rounded-sm bg-white" />
                PERJURY
              </span>
            </div>
          </div>

          <div className="mt-4 space-y-4">
            {STRATA_META.map((st) => {
              const bBucket = baseline.by_stratum?.[st.key];
              const pBucket = perjury.by_stratum?.[st.key];
              const bPct = Math.round(
                Number(bBucket?.verdict_accuracy || 0) * 100
              );
              const pPct = Math.round(
                Number(pBucket?.verdict_accuracy || 0) * 100
              );
              const count = pBucket?.count ?? bBucket?.count ?? 0;

              return (
                <div key={st.key} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-zinc-300">
                      {st.label}{" "}
                      <span className="font-mono text-[10px] text-zinc-600">
                        (n={count})
                      </span>
                    </span>
                    <span className="font-mono text-[11px]">
                      <span className="text-zinc-500">{bPct}%</span>
                      <span className="mx-1.5 text-zinc-700">→</span>
                      <strong className="text-white">{pPct}%</strong>
                    </span>
                  </div>

                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.07]">
                    <div
                      className="h-full rounded-full bg-zinc-600 transition-all duration-500"
                      style={{ width: `${bPct}%` }}
                    />
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/[0.07]">
                    <div
                      className="h-full rounded-full bg-white transition-all duration-500"
                      style={{ width: `${pPct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 4-Tier Perjury Breakdown Strip */}
        <div className="vesper-glass flex flex-col justify-between rounded-2xl p-5">
          <div>
            <div className="flex items-center justify-between">
              <h3 className="text-base font-medium text-white">
                4-Tier Bailiff{" "}
                <span className="font-serif text-lg italic font-normal text-zinc-300">
                  Breakdown
                </span>
              </h3>
              <span className="font-mono text-[11px] text-zinc-500">
                {totalExhibitsAudited} Exhibits Audited
              </span>
            </div>

            <div className="mt-4 flex h-3 w-full overflow-hidden rounded-full bg-white/[0.07]">
              {TIER_SEGMENTS.map((seg) => {
                const count = Number(breakdown[seg.key] || 0);
                const widthPct =
                  totalExhibitsAudited > 0
                    ? (count / totalExhibitsAudited) * 100
                    : 0;
                if (widthPct <= 0) return null;
                return (
                  <div
                    key={seg.key}
                    className={`${seg.barCls} h-full transition-all duration-500`}
                    style={{ width: `${widthPct}%` }}
                    title={`${seg.label}: ${count} (${widthPct.toFixed(1)}%)`}
                  />
                );
              })}
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
              {TIER_SEGMENTS.map((seg) => {
                const count = Number(breakdown[seg.key] || 0);
                const share =
                  totalExhibitsAudited > 0
                    ? ((count / totalExhibitsAudited) * 100).toFixed(1)
                    : "0.0";
                return (
                  <div
                    key={seg.key}
                    className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className={`h-1.5 w-1.5 rounded-full ${seg.dotCls}`} />
                      <span
                        className={`font-mono text-[10px] uppercase ${seg.textCls}`}
                      >
                        {seg.label}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-baseline justify-between">
                      <span className="font-mono text-xl font-medium text-white">
                        {count}
                      </span>
                      <span className="font-mono text-[10px] text-zinc-600">
                        {share}%
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <p className="mt-4 text-[11px] leading-relaxed text-zinc-500">
            Fabricated quotes and context amputations are sealed before jury
            deliberation; paywalled sources are excluded neutrally with 0%
            credibility penalty.
          </p>
        </div>
      </div>

      {/* Filterable Per-Claim Audit Table */}
      <div className="vesper-glass rounded-2xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.08] pb-4">
          <h3 className="text-base font-medium text-white">
            Per-Claim{" "}
            <span className="font-serif text-lg italic font-normal text-zinc-300">
              Audit Log
            </span>
          </h3>

          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setActiveStratum("all")}
              className={`rounded-lg px-2.5 py-1 font-mono text-[10px] uppercase transition ${
                activeStratum === "all"
                  ? "bg-white text-[#050507] font-medium"
                  : "border border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-white"
              }`}
            >
              All ({records.length})
            </button>
            {STRATA_META.map((st) => {
              const cnt = records.filter((r) => r.stratum === st.key).length;
              return (
                <button
                  key={st.key}
                  type="button"
                  onClick={() => setActiveStratum(st.key)}
                  className={`rounded-lg px-2.5 py-1 font-mono text-[10px] uppercase transition ${
                    activeStratum === st.key
                      ? "bg-white text-[#050507] font-medium"
                      : "border border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:text-white"
                  }`}
                >
                  {st.shortLabel} ({cnt})
                </button>
              );
            })}
          </div>
        </div>

        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-white/[0.08] font-mono text-[10px] uppercase text-zinc-500">
              <tr>
                <th className="px-3 py-2.5">ID</th>
                <th className="px-3 py-2.5">Statement / Chatbot Extract</th>
                <th className="px-3 py-2.5">Expected</th>
                <th className="px-3 py-2.5">Baseline</th>
                <th className="px-3 py-2.5">PERJURY</th>
                <th className="px-3 py-2.5">Catches</th>
                <th className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {filteredRecords.map((row) => {
                const stMeta = STRATA_BY_KEY[row.stratum] || STRATA_META[0];
                return (
                  <tr
                    key={row.id}
                    className="transition hover:bg-white/[0.025]"
                  >
                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      <div className="font-mono text-xs font-medium text-white">
                        {row.id}
                      </div>
                      <span className="mt-1 inline-block rounded border border-white/10 bg-white/[0.04] px-1.5 py-0.5 font-mono text-[9px] uppercase text-zinc-400">
                        {stMeta.shortLabel}
                      </span>
                    </td>

                    <td
                      className="max-w-md px-3 py-3 align-top text-xs leading-relaxed text-zinc-300"
                      title={row.input_text}
                    >
                      {row.input_text.length > 135
                        ? `${row.input_text.slice(0, 135)}…`
                        : row.input_text}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      <span
                        className={`rounded px-2 py-0.5 font-mono text-[10px] uppercase ${verdictPillCls(
                          row.expected_verdict
                        )}`}
                      >
                        {row.expected_verdict}
                      </span>
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      <div className="flex items-center gap-1.5">
                        {row.baseline_correct ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 text-red-400" />
                        )}
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${verdictPillCls(
                            row.baseline_verdict
                          )}`}
                        >
                          {row.baseline_verdict}
                        </span>
                        <span className="font-mono text-[10px] text-zinc-500">
                          {Math.round(
                            Number(row.baseline_confidence || 0) * 100
                          )}
                          %
                        </span>
                      </div>
                      {Number(row.baseline_unsupported_citations || 0) > 0 ? (
                        <div className="mt-1 font-mono text-[10px] text-red-300">
                          {row.baseline_unsupported_citations}/
                          {row.baseline_total_citations} unsupported
                        </div>
                      ) : null}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      <div className="flex items-center gap-1.5">
                        {row.perjury_correct ? (
                          <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <HelpCircle className="h-3.5 w-3.5 text-amber-400" />
                        )}
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${verdictPillCls(
                            row.perjury_verdict
                          )}`}
                        >
                          {row.perjury_verdict === "HUNG_JURY"
                            ? "HUNG JURY"
                            : row.perjury_verdict}
                        </span>
                        <span className="font-mono text-[10px] text-zinc-500">
                          {Math.round(
                            Number(row.perjury_confidence || 0) * 100
                          )}
                          %
                        </span>
                      </div>
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 align-top font-mono text-xs">
                      {Number(row.perjury_strikes || 0) > 0 ? (
                        <span className="inline-flex items-center gap-1 rounded border border-red-500/35 bg-red-500/10 px-2 py-0.5 text-[10px] text-red-200">
                          <AlertOctagon className="h-3 w-3 text-red-400" />
                          {row.perjury_strikes}
                        </span>
                      ) : (
                        <span className="text-[11px] text-zinc-600">0</span>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 text-right align-top">
                      <button
                        type="button"
                        onClick={() =>
                          onTryInCourtroom?.({
                            mode: row.mode || "claim",
                            inputText: row.input_text,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/[0.04] px-2.5 py-1 font-mono text-[10px] uppercase text-zinc-200 transition hover:border-white/35 hover:bg-white hover:text-[#050507]"
                      >
                        Try in Courtroom
                        <ArrowUpRight className="h-3 w-3" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
