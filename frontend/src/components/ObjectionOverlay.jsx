import React, { useEffect } from "react";
import { AlertOctagon, ArrowUpRight, ScanSearch, X } from "lucide-react";
import { buildDiffSegments } from "../utils/diffSegments.js";
import { getPlainBailiffMeta } from "../utils/plainLabels.js";

function plainToastHeadline(tier) {
  switch (tier) {
    case "PERJURY_CONTEXT_AMPUTATION":
      return "OBJECTION · Caught Cropping Context (-20%)";
    case "PERJURY_FABRICATED":
      return "OBJECTION · Caught Fake Quote (-25%)";
    case "PERJURY_OVERREACH":
      return "OBJECTION · Exaggerated Beyond Quote (-10%)";
    default:
      return "OBJECTION · Quote Flagged";
  }
}

export default function ObjectionOverlay({
  activeObjectionBanner = null,
  inspectedExhibit = null,
  onDismissBanner,
  onOpenDiffDrawer,
  onCloseDiffDrawer,
}) {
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
  const bannerSide =
    activeObjectionBanner?.side === "prosecution"
      ? "Prosecution AI"
      : "Defence AI";

  const contextDiff = inspectedExhibit?.bailiff?.context_diff || null;
  const diffSegments = contextDiff ? buildDiffSegments(contextDiff) : [];
  const inspectedMeta = inspectedExhibit
    ? getPlainBailiffMeta(
        inspectedExhibit.bailiff?.tier,
        inspectedExhibit.bailiff?.fuzzy_match_score
      )
    : null;

  return (
    <>
      {/* 1. Sleek Non-Blocking Top-Right OBJECTION Toast */}
      {activeObjectionBanner ? (
        <div
          role="status"
          aria-live="assertive"
          className="animate-objection-toast fixed right-4 top-20 z-50 w-[92vw] max-w-md rounded-2xl border border-red-500/55 bg-[#0d0e12]/98 p-4 text-zinc-100 shadow-2xl backdrop-blur-xl sm:right-6"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="mt-0.5 rounded-xl border border-red-500/35 bg-red-500/15 p-2">
                <AlertOctagon className="h-4 w-4 text-red-400" />
              </div>

              <div className="min-w-0">
                <div className="text-xs font-semibold text-red-300">
                  {plainToastHeadline(bannerTier)}
                </div>
                <p className="mt-0.5 text-xs text-zinc-300">
                  {bannerSide} on{" "}
                  <span className="font-mono text-white">
                    {activeObjectionBanner.exhibit_id}
                  </span>
                </p>
                {activeObjectionBanner.bailiff?.rationale ? (
                  <p className="mt-1 line-clamp-2 text-xs text-zinc-400">
                    {activeObjectionBanner.bailiff.rationale}
                  </p>
                ) : null}
              </div>
            </div>

            <button
              type="button"
              onClick={onDismissBanner}
              aria-label="Dismiss objection alert"
              className="rounded-lg p-1 text-zinc-500 transition hover:bg-white/10 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={() => {
                onOpenDiffDrawer?.(activeObjectionBanner);
                onDismissBanner?.();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-[#060608] transition hover:bg-zinc-200"
            >
              <ScanSearch className="h-3.5 w-3.5" />
              {bannerTier === "PERJURY_CONTEXT_AMPUTATION"
                ? "See What Was Cut"
                : "Inspect Quote Check"}
            </button>
          </div>
        </div>
      ) : null}

      {/* 2. Slide-Out ±500-Char Context Diff Drawer */}
      {inspectedExhibit ? (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-black/75 backdrop-blur-sm"
          onClick={onCloseDiffDrawer}
          role="dialog"
          aria-modal="true"
          aria-label={`Source Quote Check for ${inspectedExhibit.exhibit_id}`}
        >
          <div
            className="animate-drawer-slide flex h-full w-full max-w-2xl flex-col border-l border-white/[0.08] bg-[#0d0e12] shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Drawer Header */}
            <div className="flex items-center justify-between gap-3 border-b border-white/[0.08] px-6 py-5">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-medium text-white">
                    {inspectedExhibit.exhibit_id}
                  </span>
                  <span className="text-xs text-zinc-400">
                    submitted by{" "}
                    <strong className="text-zinc-200">
                      {inspectedExhibit.side === "prosecution"
                        ? "Prosecution AI"
                        : "Defence AI"}
                    </strong>
                  </span>
                  {inspectedMeta ? (
                    <span
                      className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${inspectedMeta.pillCls}`}
                    >
                      {inspectedMeta.label}
                    </span>
                  ) : null}
                </div>
                <h3 className="mt-1.5 text-lg font-medium text-white">
                  {inspectedExhibit.bailiff?.tier ===
                  "PERJURY_CONTEXT_AMPUTATION" ? (
                    <>
                      What the AI Lawyer{" "}
                      <span className="font-serif text-xl italic font-normal text-zinc-300">
                        Left Out
                      </span>
                    </>
                  ) : (
                    <>
                      Source{" "}
                      <span className="font-serif text-xl italic font-normal text-zinc-300">
                        Quote Check
                      </span>
                    </>
                  )}
                </h3>
              </div>

              <button
                type="button"
                onClick={onCloseDiffDrawer}
                aria-label="Close drawer"
                className="rounded-xl border border-white/10 bg-[#060608] p-2 text-zinc-400 transition hover:border-white/25 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Drawer Body */}
            <div className="flex-1 space-y-5 overflow-y-auto p-6">
              {/* Plain Summary Metrics */}
              <div className="grid grid-cols-3 gap-3">
                <div className="rounded-xl border border-white/[0.08] bg-[#060608] p-3.5">
                  <div className="text-[11px] text-zinc-500">
                    Exact Text Match
                  </div>
                  <div className="mt-1 font-mono text-sm font-medium text-white">
                    {Number(
                      inspectedExhibit.bailiff?.fuzzy_match_score ?? 0
                    ).toFixed(1)}
                    %
                  </div>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#060608] p-3.5">
                  <div className="text-[11px] text-zinc-500">
                    Credibility Impact
                  </div>
                  <div
                    className={`mt-1 font-mono text-sm font-medium ${
                      (inspectedExhibit.bailiff?.credibility_penalty ?? 0) < 0
                        ? "text-red-400"
                        : "text-zinc-200"
                    }`}
                  >
                    {inspectedExhibit.bailiff?.credibility_penalty ?? 0}%
                  </div>
                </div>
                <div className="rounded-xl border border-white/[0.08] bg-[#060608] p-3.5">
                  <div className="text-[11px] text-zinc-500">Cited Source</div>
                  <div className="mt-1 font-mono text-sm font-medium text-zinc-200">
                    {inspectedExhibit.source_id}
                  </div>
                </div>
              </div>

              {/* What the Lawyer Claimed */}
              <div className="rounded-2xl border border-white/[0.08] bg-[#060608] p-4">
                <div className="text-xs font-medium text-zinc-400">
                  What the AI lawyer argued:
                </div>
                <p className="mt-1.5 text-sm leading-relaxed text-white">
                  {inspectedExhibit.argument}
                </p>

                <div className="mt-4 text-xs font-medium text-zinc-400">
                  Quote submitted by the lawyer:
                </div>
                <blockquote className="mt-1.5 rounded-xl border border-white/[0.08] bg-[#0d0e12] p-3 font-mono text-xs leading-relaxed text-zinc-200">
                  &ldquo;{inspectedExhibit.quote}&rdquo;
                </blockquote>
              </div>

              {/* Why It Was Flagged / Verified */}
              <div
                className={`rounded-2xl border p-4 ${
                  (inspectedExhibit.bailiff?.credibility_penalty ?? 0) < 0
                    ? "border-red-500/30 bg-red-950/20"
                    : "border-white/[0.08] bg-[#060608]"
                }`}
              >
                <div className="text-xs font-medium text-zinc-300">
                  Fact-checker explanation:
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-zinc-200">
                  {contextDiff?.contradiction_reason ||
                    inspectedExhibit.bailiff?.rationale}
                </p>
              </div>

              {/* ±500-Char Primary Source Window with Clear 2-Item Color Legend */}
              {contextDiff ? (
                <div className="rounded-2xl border border-white/[0.08] bg-[#060608] p-5">
                  <div className="text-xs font-medium text-white">
                    Original Source Text (±500 characters around quote)
                  </div>

                  {/* Mandatory 2-Item Plain-English Color Legend */}
                  <div className="mt-3 flex flex-col gap-2 rounded-xl border border-white/[0.07] bg-[#0d0e12] p-3 text-xs sm:flex-row sm:items-center sm:gap-5">
                    <div className="inline-flex items-center gap-2 text-zinc-200">
                      <span className="rounded border-b-2 border-amber-400 bg-amber-500/20 px-2 py-0.5 font-mono text-[11px] text-amber-200">
                        Amber highlight
                      </span>
                      <span>= What the AI lawyer quoted</span>
                    </div>
                    <div className="inline-flex items-center gap-2 text-zinc-200">
                      <span className="rounded border-b-2 border-red-500 bg-red-500/20 px-2 py-0.5 font-mono text-[11px] text-red-200">
                        Red highlight
                      </span>
                      <span>= What the AI lawyer left out</span>
                    </div>
                  </div>

                  <p className="mt-4 whitespace-pre-wrap font-mono text-xs leading-relaxed text-zinc-400">
                    {diffSegments.map((seg, idx) => {
                      if (seg.type === "omitted") {
                        return (
                          <mark key={idx} className="diff-span-omitted">
                            {seg.text}
                          </mark>
                        );
                      }
                      if (seg.type === "quote") {
                        return (
                          <mark key={idx} className="diff-span-quote">
                            {seg.text}
                          </mark>
                        );
                      }
                      return <span key={idx}>{seg.text}</span>;
                    })}
                  </p>
                </div>
              ) : null}
            </div>

            {/* Drawer Footer */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.08] px-6 py-4">
              <span className="truncate font-mono text-xs text-zinc-500">
                {inspectedExhibit.source_title || inspectedExhibit.source_id}
              </span>

              <div className="flex items-center gap-2">
                {inspectedExhibit.source_url ? (
                  <a
                    href={inspectedExhibit.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-xl border border-white/12 bg-[#060608] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/30 hover:text-white"
                  >
                    Read Full Source
                    <ArrowUpRight className="h-3.5 w-3.5" />
                  </a>
                ) : null}

                <button
                  type="button"
                  onClick={onCloseDiffDrawer}
                  className="rounded-xl bg-white px-4 py-2 text-xs font-medium text-[#060608] transition hover:bg-zinc-200"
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
