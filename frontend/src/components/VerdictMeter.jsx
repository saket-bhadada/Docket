import React from "react";
import { AlertTriangle, Flame, Scale, Shield } from "lucide-react";

const PHASE_STEPS = [
  { key: "discovery", label: "Discovery" },
  { key: "opening", label: "Opening" },
  { key: "bailiff", label: "Bailiff Check" },
  { key: "cross_exam", label: "Cross-Exam" },
  { key: "deliberation", label: "Deliberation" },
  { key: "complete", label: "Verdict Locked" },
];

const PHASE_INDEX = {
  idle: -1,
  discovery: 0,
  opening: 1,
  bailiff: 2,
  cross_exam: 3,
  deliberation: 4,
  complete: 5,
};

function leanDescriptor(score) {
  if (score <= 35) {
    return {
      text: "PROSECUTION LEAN · REFUTED",
      color: "text-red-400",
    };
  }
  if (score >= 65) {
    return {
      text: "DEFENCE LEAN · SUPPORTED",
      color: "text-emerald-400",
    };
  }
  return {
    text: "CONTESTED · BALANCED RECORD",
    color: "text-amber-300",
  };
}

export default function VerdictMeter({
  meterScore = 50.0,
  credibility = {
    prosecution: 100,
    defence: 100,
    prosecution_strikes: 0,
    defence_strikes: 0,
  },
  activePhase = "idle",
  status = "idle",
}) {
  const clampedMeter = Math.max(0, Math.min(100, Number(meterScore) || 50));
  const prosCred = Math.max(0, Math.min(100, Number(credibility.prosecution ?? 100)));
  const defCred = Math.max(0, Math.min(100, Number(credibility.defence ?? 100)));
  const prosStrikes = Number(credibility.prosecution_strikes ?? 0);
  const defStrikes = Number(credibility.defence_strikes ?? 0);

  const currentIdx = PHASE_INDEX[activePhase] ?? -1;
  const lean = leanDescriptor(clampedMeter);

  return (
    <section
      aria-label="Live Verdict Meter and Credibility Ledgers"
      className="sticky top-0 z-30 rounded-xl border border-court-border bg-court-panel/95 px-4 py-3.5 shadow-2xl backdrop-blur-md sm:px-5"
    >
      <div className="grid grid-cols-1 items-center gap-4 lg:grid-cols-[250px_1fr_250px] xl:grid-cols-[280px_1fr_280px]">
        {/* Left: Prosecution Credibility Ledger */}
        <div className="rounded-lg border border-red-500/20 bg-court-bg/80 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-red-400">
              <Flame className="h-3.5 w-3.5" />
              Prosecution
            </span>
            <span className="font-mono text-xs font-bold text-slate-200">
              {prosCred}% Credibility
            </span>
          </div>

          <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
            <div
              className="h-full rounded-full bg-gradient-to-r from-red-600 to-red-400 transition-all duration-500 ease-out"
              style={{ width: `${prosCred}%` }}
            />
          </div>

          <div className="mt-1.5 flex items-center justify-between text-[11px]">
            <span className="text-slate-500">Refutes Statement</span>
            <span
              className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                prosStrikes > 0
                  ? "bg-red-500/20 text-red-300 ring-1 ring-red-500/40"
                  : "bg-slate-800/80 text-slate-400"
              }`}
            >
              {prosStrikes > 0 ? <AlertTriangle className="h-2.5 w-2.5" /> : null}
              {prosStrikes} {prosStrikes === 1 ? "Perjury Strike" : "Perjury Strikes"}
            </span>
          </div>
        </div>

        {/* Center: Live 50/50 Tug-of-War Verdict Meter */}
        <div className="px-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-red-400">
              ← 0 · Refuted
            </span>

            <div className="flex items-center gap-2">
              <Scale className="h-3.5 w-3.5 text-amber-400" />
              <span className="font-mono text-sm font-bold text-slate-100">
                {clampedMeter.toFixed(1)}
              </span>
              <span className={`font-mono text-[11px] font-semibold ${lean.color}`}>
                {status === "idle" ? "50.0 · AWAITING TRIAL" : lean.text}
              </span>
            </div>

            <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-emerald-400">
              Supported · 100 →
            </span>
          </div>

          {/* Tug-of-war gradient track + animated marker */}
          <div className="relative mt-2 h-4 w-full rounded-full border border-court-border bg-court-bg p-0.5">
            <div
              className="h-full w-full rounded-full opacity-85"
              style={{
                background:
                  "linear-gradient(90deg, rgba(239,68,68,0.82) 0%, rgba(239,68,68,0.32) 38%, rgba(245,158,11,0.28) 50%, rgba(16,185,129,0.32) 62%, rgba(16,185,129,0.82) 100%)",
              }}
            />

            {/* Neutral 50.0 center gavel tick */}
            <div
              className="pointer-events-none absolute bottom-0 top-0 w-0.5 -translate-x-1/2 bg-slate-300/50"
              style={{ left: "50%" }}
              title="50.0 Neutral Baseline"
            />

            {/* Live needle indicator */}
            <div
              className="pointer-events-none absolute top-1/2 -translate-x-1/2 -translate-y-1/2 transition-all duration-500 ease-out"
              style={{ left: `${clampedMeter}%` }}
            >
              <div className="h-5 w-3 rounded-sm border-2 border-white bg-amber-400 shadow-[0_0_14px_rgba(245,158,11,0.9)]" />
            </div>
          </div>

          {/* Phase progression strip */}
          <div className="mt-2.5 flex flex-wrap items-center justify-center gap-1 sm:gap-1.5">
            {PHASE_STEPS.map((step, idx) => {
              const isCurrent =
                idx === currentIdx && status === "streaming" && step.key !== "complete";
              const isDone =
                currentIdx > idx || (step.key === "complete" && status === "complete");
              return (
                <React.Fragment key={step.key}>
                  <span
                    className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide transition ${
                      isCurrent
                        ? "bg-amber-500/20 text-amber-200 ring-1 ring-amber-400/50"
                        : isDone
                        ? "bg-slate-800 text-slate-200"
                        : "text-slate-500"
                    }`}
                  >
                    {step.label}
                  </span>
                  {idx < PHASE_STEPS.length - 1 ? (
                    <span className="font-mono text-[10px] text-slate-700">›</span>
                  ) : null}
                </React.Fragment>
              );
            })}
          </div>
        </div>

        {/* Right: Defence Credibility Ledger */}
        <div className="rounded-lg border border-emerald-500/20 bg-court-bg/80 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-emerald-400">
              <Shield className="h-3.5 w-3.5" />
              Defence
            </span>
            <span className="font-mono text-xs font-bold text-slate-200">
              {defCred}% Credibility
            </span>
          </div>

          <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
            <div
              className="h-full rounded-full bg-gradient-to-r from-emerald-600 to-emerald-400 transition-all duration-500 ease-out"
              style={{ width: `${defCred}%` }}
            />
          </div>

          <div className="mt-1.5 flex items-center justify-between text-[11px]">
            <span className="text-slate-500">Supports Statement</span>
            <span
              className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                defStrikes > 0
                  ? "bg-red-500/20 text-red-300 ring-1 ring-red-500/40"
                  : "bg-slate-800/80 text-slate-400"
              }`}
            >
              {defStrikes > 0 ? <AlertTriangle className="h-2.5 w-2.5" /> : null}
              {defStrikes} {defStrikes === 1 ? "Perjury Strike" : "Perjury Strikes"}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
