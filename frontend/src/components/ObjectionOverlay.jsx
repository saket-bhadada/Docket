import React, { useEffect } from "react";
import {
  AlertOctagon,
  ExternalLink,
  ScanSearch,
  ShieldAlert,
  X,
} from "lucide-react";
import { buildDiffSegments } from "../utils/diffSegments.js";

function objectionStampTitle(tier) {
  switch (tier) {
    case "PERJURY_CONTEXT_AMPUTATION":
      return "OBJECTION! — PERJURY: CONTEXT AMPUTATION";
    case "PERJURY_FABRICATED":
      return "OBJECTION! — PERJURY: FABRICATED QUOTE";
    case "PERJURY_OVERREACH":
      return "OBJECTION! — PERJURY: ARGUMENT OVERREACH";
    default:
      return "OBJECTION! — EXHIBIT EXCLUDED";
  }
}

export default function ObjectionOverlay({
  activeObjectionBanner = null,
  inspectedExhibit = null,
  onDismissBanner,
  onOpenDiffDrawer,
  onCloseDiffDrawer,
}) {
  // Close drawer on Escape key
  useEffect(() => {
    if (!inspectedExhibit) return undefined;
    const handleKeyDown = (e) => {
      if (e.key === "Escape") {
        onCloseDiffDrawer?.();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [inspectedExhibit, onCloseDiffDrawer]);

  const bannerTier = activeObjectionBanner?.bailiff?.tier;
  const bannerPenalty = activeObjectionBanner?.bailiff?.credibility_penalty ?? 0;
  const bannerSide =
    activeObjectionBanner?.side === "prosecution" ? "PROSECUTION" : "DEFENCE";

  const contextDiff = inspectedExhibit?.bailiff?.context_diff || null;
  const diffSegments = contextDiff ? buildDiffSegments(contextDiff) : [];

  return (
    <>
      {/* 1. Live Flashing OBJECTION! Top-Center Stamp Banner */}
      {activeObjectionBanner ? (
        <div
          role="status"
          aria-live="assertive"
          className="animate-objection-slam fixed left-1/2 top-20 z-40 w-[94vw] max-w-xl -translate-x-1/2 rounded-xl border-2 border-red-500 bg-[#180a0e]/95 px-4 py-3 text-red-100 backdrop-blur-md"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="mt-0.5 rounded-lg bg-red-500/20 p-2 ring-1 ring-red-500/50">
                <AlertOctagon className="h-5 w-5 text-red-400" />
              </div>

              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-extrabold uppercase tracking-wider text-red-300">
                    {objectionStampTitle(bannerTier)}
                  </span>
                </div>

                <p className="mt-1 font-mono text-xs text-red-100/90">
                  Exhibit{" "}
                  <span className="font-bold text-white">
                    {activeObjectionBanner.exhibit_id}
                  </span>{" "}
                  · {bannerSide} docked{" "}
                  <span className="rounded bg-red-500/30 px-1.5 py-0.5 font-bold text-red-100">
                    {bannerPenalty}% Credibility
                  </span>
                </p>

                {activeObjectionBanner.bailiff?.rationale ? (
                  <p className="mt-1 line-clamp-2 text-xs text-red-200/80">
                    {activeObjectionBanner.bailiff.rationale}
                  </p>
                ) : null}
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  onOpenDiffDrawer?.(activeObjectionBanner);
                  onDismissBanner?.();
                }}
                className="inline-flex items-center gap-1 rounded-md border border-red-400/60 bg-red-500/25 px-2.5 py-1 font-mono text-[11px] font-bold uppercase text-white transition hover:bg-red-500/40"
              >
                <ScanSearch className="h-3.5 w-3.5" />
                {bannerTier === "PERJURY_CONTEXT_AMPUTATION"
                  ? "View Diff"
                  : "Inspect"}
              </button>
              <button
                type="button"
                onClick={onDismissBanner}
                aria-label="Dismiss objection banner"
                className="rounded-md p-1 text-red-300 transition hover:bg-red-500/20 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* 2. Slide-Out ±500-Char Context Diff & Forensic Bailiff Drawer */}
      {inspectedExhibit ? (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm"
          onClick={onCloseDiffDrawer}
          role="dialog"
          aria-modal="true"
          aria-label={`Forensic Audit for Exhibit ${inspectedExhibit.exhibit_id}`}
        >
          <div
            className="animate-drawer-slide flex h-full w-full max-w-2xl flex-col border-l border-court-border bg-court-panel shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Drawer Header */}
            <div className="flex items-center justify-between gap-3 border-b border-court-border bg-court-bg/90 px-5 py-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-amber-400" />
                  <span className="font-mono text-xs font-bold uppercase tracking-wider text-amber-300">
                    Bailiff Forensic Audit
                  </span>
                  <span className="rounded bg-court-elevated px-2 py-0.5 font-mono text-xs font-bold text-white ring-1 ring-court-border">
                    {inspectedExhibit.exhibit_id}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 font-mono text-[10px] font-bold uppercase ${
                      inspectedExhibit.side === "prosecution"
                        ? "bg-red-500/15 text-red-300"
                        : "bg-emerald-500/15 text-emerald-300"
                    }`}
                  >
                    {inspectedExhibit.side}
                  </span>
                </div>
                <h3 className="mt-1 font-display text-lg font-bold text-slate-100">
                  {inspectedExhibit.bailiff?.tier ===
                  "PERJURY_CONTEXT_AMPUTATION"
                    ? "±500-Character Context Amputation Diff"
                    : `Exhibit Verification (${inspectedExhibit.bailiff?.tier})`}
                </h3>
              </div>

              <button
                type="button"
                onClick={onCloseDiffDrawer}
                aria-label="Close forensic drawer"
                className="rounded-lg border border-court-border bg-court-elevated p-2 text-slate-300 transition hover:border-slate-500 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Drawer Body */}
            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              {/* Telemetry Pills */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-lg border border-court-border bg-court-bg p-2.5">
                  <div className="font-mono text-[10px] uppercase text-slate-500">
                    Bailiff Ruling
                  </div>
                  <div className="mt-1 truncate font-mono text-xs font-bold text-slate-100">
                    {inspectedExhibit.bailiff?.tier}
                  </div>
                </div>
                <div className="rounded-lg border border-court-border bg-court-bg p-2.5">
                  <div className="font-mono text-[10px] uppercase text-slate-500">
                    Fuzzy Quote Match
                  </div>
                  <div className="mt-1 font-mono text-xs font-bold text-emerald-300">
                    {Number(
                      inspectedExhibit.bailiff?.fuzzy_match_score ?? 0
                    ).toFixed(1)}
                    %
                  </div>
                </div>
                <div className="rounded-lg border border-court-border bg-court-bg p-2.5">
                  <div className="font-mono text-[10px] uppercase text-slate-500">
                    Credibility Penalty
                  </div>
                  <div
                    className={`mt-1 font-mono text-xs font-bold ${
                      (inspectedExhibit.bailiff?.credibility_penalty ?? 0) < 0
                        ? "text-red-400"
                        : "text-slate-200"
                    }`}
                  >
                    {inspectedExhibit.bailiff?.credibility_penalty ?? 0}%
                  </div>
                </div>
                <div className="rounded-lg border border-court-border bg-court-bg p-2.5">
                  <div className="font-mono text-[10px] uppercase text-slate-500">
                    Meter Swing
                  </div>
                  <div className="mt-1 font-mono text-xs font-bold text-amber-300">
                    {Number(inspectedExhibit.bailiff?.meter_delta ?? 0) > 0
                      ? `+${Number(inspectedExhibit.bailiff.meter_delta).toFixed(
                          1
                        )}`
                      : Number(
                          inspectedExhibit.bailiff?.meter_delta ?? 0
                        ).toFixed(1)}
                  </div>
                </div>
              </div>

              {/* Counsel's Claim vs Submitted Quote */}
              <div className="rounded-xl border border-court-border bg-court-bg/80 p-4">
                <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
                  Counsel’s Argument ({inspectedExhibit.round})
                </div>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-100">
                  {inspectedExhibit.argument}
                </p>

                <div className="mt-3 font-mono text-[10px] font-bold uppercase tracking-wider text-amber-300">
                  Submitted Quote ({inspectedExhibit.source_id})
                </div>
                <blockquote className="mt-1.5 rounded-lg border border-amber-500/25 bg-amber-500/10 p-3 font-mono text-xs leading-relaxed text-amber-100">
                  “{inspectedExhibit.quote}”
                </blockquote>
              </div>

              {/* Bailiff Contradiction / Rationale Card */}
              <div className="rounded-xl border border-red-500/30 bg-red-950/20 p-4">
                <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-red-300">
                  {contextDiff?.contradiction_reason
                    ? "Bailiff Contradiction Finding"
                    : "Bailiff Audit Rationale"}
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-red-100">
                  {contextDiff?.contradiction_reason ||
                    inspectedExhibit.bailiff?.rationale}
                </p>
                {contextDiff?.contradiction_reason &&
                inspectedExhibit.bailiff?.rationale &&
                contextDiff.contradiction_reason !==
                  inspectedExhibit.bailiff.rationale ? (
                  <p className="mt-2 text-xs text-slate-300">
                    {inspectedExhibit.bailiff.rationale}
                  </p>
                ) : null}
              </div>

              {/* ±500-Char Highlighted Source Window */}
              {contextDiff ? (
                <div className="rounded-xl border border-court-border bg-court-bg p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-court-border pb-2.5">
                    <span className="font-mono text-[11px] font-bold uppercase tracking-wider text-slate-200">
                      ±500-Char Primary Source Window
                    </span>

                    <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
                      <span className="rounded border-b-2 border-amber-400 bg-amber-500/20 px-2 py-0.5 text-amber-200">
                        [LAWYER QUOTE]
                      </span>
                      <span className="rounded border-b-2 border-red-500 bg-red-500/25 px-2 py-0.5 font-semibold text-red-200">
                        [OMITTED CONTEXT]
                      </span>
                    </div>
                  </div>

                  <p className="mt-3 whitespace-pre-wrap font-mono text-xs leading-relaxed text-slate-300">
                    {diffSegments.map((seg, idx) => {
                      if (seg.type === "omitted") {
                        return (
                          <mark
                            key={idx}
                            className="diff-span-omitted bg-red-500/25 border-b-2 border-red-500 px-1 py-0.5 font-semibold text-red-200 rounded-sm"
                          >
                            {seg.text}
                          </mark>
                        );
                      }
                      if (seg.type === "quote") {
                        return (
                          <mark
                            key={idx}
                            className="diff-span-quote"
                          >
                            {seg.text}
                          </mark>
                        );
                      }
                      return <span key={idx}>{seg.text}</span>;
                    })}
                  </p>

                  {/* Explicit Omitted Sentence Callout (essential when omitted_start is null or for instant reading) */}
                  {contextDiff.omitted_sentence ? (
                    <div className="mt-4 rounded-lg border border-red-500/40 bg-red-500/15 p-3">
                      <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-red-300">
                        [OMITTED CONTEXT] Excised by Counsel
                      </div>
                      <p className="mt-1 font-mono text-xs font-semibold leading-relaxed text-red-100">
                        “{contextDiff.omitted_sentence}”
                      </p>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>

            {/* Drawer Footer */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-court-border bg-court-bg/90 px-5 py-3.5">
              <span className="truncate font-mono text-xs text-slate-400">
                {inspectedExhibit.source_title || inspectedExhibit.source_id}
              </span>

              <div className="flex items-center gap-2">
                {inspectedExhibit.source_url ? (
                  <a
                    href={inspectedExhibit.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3.5 py-1.5 font-mono text-xs font-semibold text-amber-200 transition hover:bg-amber-500/25"
                  >
                    Open Original Source
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                ) : null}

                <button
                  type="button"
                  onClick={onCloseDiffDrawer}
                  className="rounded-lg border border-court-border bg-court-elevated px-3.5 py-1.5 text-xs font-semibold text-slate-300 transition hover:text-white"
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
