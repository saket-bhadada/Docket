import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  GitBranch,
  KeyRound,
  Loader2,
  MinusCircle,
  RotateCcw,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  formatSourceStatusPlain,
  getPlainBailiffMeta,
} from "../utils/plainLabels.js";

const REINSTATABLE_TIERS = new Set([
  "PERJURY_FABRICATED",
  "PERJURY_CONTEXT_AMPUTATION",
]);

export default function EvidenceBoard({
  sources = [],
  exhibits = [],
  status = "idle",
  hasRuling = false,
  hoveredExhibitId = null,
  onHoverExhibit,
  onInspectExhibit,
  exhibitBadges = {},
  removedExhibitIds = [],
  reinstatedExhibitIds = [],
  isReVoting = false,
  counterfactualError = null,
  onTogglePullExhibit,
  onToggleReinstateExhibit,
  onResetCounterfactuals,
  isStressTesting = false,
  stressTestResult = null,
  onRunStressTest,
}) {
  const boardRef = useRef(null);
  const sourceNodeRefs = useRef({});
  const exhibitPinRefs = useRef({});

  const [activeFilter, setActiveFilter] = useState("all"); // "all" | "verified" | "perjury" | "sources"
  const [showSourceMap, setShowSourceMap] = useState(false);
  const [hoveredSourceId, setHoveredSourceId] = useState(null);
  const [svgSize, setSvgSize] = useState({ width: 0, height: 0 });
  const [threads, setThreads] = useState([]);

  const removedSet = useMemo(() => new Set(removedExhibitIds), [removedExhibitIds]);
  const reinstatedSet = useMemo(
    () => new Set(reinstatedExhibitIds),
    [reinstatedExhibitIds]
  );

  const canInteractCounterfactual = status === "complete" && hasRuling;
  const hasCounterfactualEdits =
    removedExhibitIds.length > 0 || reinstatedExhibitIds.length > 0;

  const verifiedExhibits = useMemo(
    () => exhibits.filter((ex) => ex.bailiff?.tier === "ADMITTED"),
    [exhibits]
  );
  const perjuryExhibits = useMemo(
    () =>
      exhibits.filter((ex) =>
        [
          "PERJURY_FABRICATED",
          "PERJURY_CONTEXT_AMPUTATION",
          "PERJURY_OVERREACH",
        ].includes(ex.bailiff?.tier)
      ),
    [exhibits]
  );

  const displayedExhibits = useMemo(() => {
    if (activeFilter === "verified") return verifiedExhibits;
    if (activeFilter === "perjury") return perjuryExhibits;
    return exhibits;
  }, [activeFilter, exhibits, perjuryExhibits, verifiedExhibits]);

  const recomputeThreads = useCallback(() => {
    if (!showSourceMap || activeFilter === "sources") {
      setThreads([]);
      return;
    }
    const boardEl = boardRef.current;
    if (!boardEl) return;

    const boardRect = boardEl.getBoundingClientRect();
    if (boardRect.width === 0 || boardRect.height === 0) return;

    setSvgSize({
      width: boardEl.offsetWidth,
      height: boardEl.offsetHeight,
    });

    const nextThreads = [];
    for (const ex of displayedExhibits) {
      const srcEl = sourceNodeRefs.current[ex.source_id];
      const pinEl = exhibitPinRefs.current[ex.exhibit_id];
      if (!srcEl || !pinEl) continue;

      const srcRect = srcEl.getBoundingClientRect();
      const pinRect = pinEl.getBoundingClientRect();

      const x1 = srcRect.left - boardRect.left + srcRect.width / 2;
      const y1 = srcRect.bottom - boardRect.top;
      const x2 = pinRect.left - boardRect.left + pinRect.width / 2;
      const y2 = pinRect.top - boardRect.top + pinRect.height / 2;

      const dy = Math.max(28, Math.abs(y2 - y1) * 0.45);
      const d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${x1.toFixed(1)} ${(
        y1 + dy
      ).toFixed(1)}, ${x2.toFixed(1)} ${(y2 - dy).toFixed(
        1
      )}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;

      nextThreads.push({
        id: `${ex.source_id}->${ex.exhibit_id}`,
        exhibitId: ex.exhibit_id,
        sourceId: ex.source_id,
        tier: ex.bailiff?.tier || "ADMITTED",
        d,
      });
    }
    setThreads(nextThreads);
  }, [activeFilter, displayedExhibits, showSourceMap]);

  useLayoutEffect(() => {
    recomputeThreads();
    if (!showSourceMap) return undefined;
    const raf = requestAnimationFrame(recomputeThreads);
    const timer = setTimeout(recomputeThreads, 220);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(timer);
    };
  }, [
    showSourceMap,
    activeFilter,
    sources,
    displayedExhibits,
    hoveredExhibitId,
    removedExhibitIds,
    reinstatedExhibitIds,
    recomputeThreads,
  ]);

  useEffect(() => {
    if (!showSourceMap) return undefined;
    const boardEl = boardRef.current;
    if (!boardEl) return undefined;

    let observer = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(recomputeThreads);
      observer.observe(boardEl);
    }
    window.addEventListener("resize", recomputeThreads);
    return () => {
      if (observer) observer.disconnect();
      window.removeEventListener("resize", recomputeThreads);
    };
  }, [recomputeThreads, showSourceMap]);

  const filterTabs = [
    { id: "all", label: "All Evidence", count: exhibits.length },
    { id: "verified", label: "Verified", count: verifiedExhibits.length },
    {
      id: "perjury",
      label: "Caught Lying (Perjury)",
      count: perjuryExhibits.length,
    },
    {
      id: "sources",
      label: `Sources (${
        sources.length > 0 ? `SRC-1..${sources.length}` : "0"
      })`,
      count: sources.length,
    },
  ];

  const isFragile =
    stressTestResult?.classification &&
    stressTestResult.classification.toUpperCase().startsWith("FRAGILE");

  const hasActiveHover = Boolean(hoveredExhibitId || hoveredSourceId);

  return (
    <section
      ref={boardRef}
      aria-label="Evidence and What-If Lab"
      className="relative rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6"
    >
      {/* Optional SVG Source-Thread Map Layer */}
      {showSourceMap && threads.length > 0 && svgSize.width > 0 ? (
        <svg
          width={svgSize.width}
          height={svgSize.height}
          className="pointer-events-none absolute inset-0 z-10 overflow-visible"
          aria-hidden="true"
        >
          {threads.map((t) => {
            const meta = getPlainBailiffMeta(t.tier);
            const isPulled = removedSet.has(t.exhibitId);
            const isReinstated = reinstatedSet.has(t.exhibitId);
            const isHighlighted =
              hoveredExhibitId === t.exhibitId ||
              hoveredSourceId === t.sourceId;

            let strokeColor = isHighlighted
              ? meta.strokeColor
              : "rgba(255,255,255,0.22)";
            if (
              t.tier === "PERJURY_FABRICATED" ||
              t.tier === "PERJURY_CONTEXT_AMPUTATION"
            ) {
              strokeColor = "#ef4444";
            }
            let dash = meta.dash === "none" ? undefined : meta.dash;
            let opacity = !hasActiveHover ? 0.3 : isHighlighted ? 0.92 : 0.08;
            let width = isHighlighted ? 2 : 1.4;

            if (isPulled) {
              opacity = 0.14;
              dash = "4 6";
            } else if (isReinstated) {
              strokeColor = "#f59e0b";
              dash = "6 3";
              opacity = 0.9;
              width = 2.1;
            }

            return (
              <path
                key={t.id}
                d={t.d}
                fill="none"
                stroke={strokeColor}
                strokeWidth={width}
                strokeDasharray={dash}
                strokeLinecap="round"
                style={{ opacity, transition: "opacity 180ms ease" }}
              />
            );
          })}
        </svg>
      ) : null}

      {/* Header + Filter Tabs + Optional Source Map Toggle */}
      <div className="relative z-20 flex flex-wrap items-center justify-between gap-4 border-b border-white/[0.07] pb-5">
        <div>
          <h2 className="text-lg font-medium text-white">
            Evidence &amp;{" "}
            <span className="font-serif text-xl italic font-normal text-zinc-300">
              What-If
            </span>{" "}
            Lab
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Every quote submitted by both AI lawyers, checked word-for-word
            against the live web sources.
          </p>
        </div>

        {activeFilter !== "sources" && sources.length > 0 && exhibits.length > 0 ? (
          <button
            type="button"
            onClick={() => setShowSourceMap((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium transition ${
              showSourceMap
                ? "border-white/30 bg-white text-[#060608]"
                : "border-white/10 bg-[#060608] text-zinc-300 hover:border-white/25 hover:text-white"
            }`}
          >
            <GitBranch className="h-3.5 w-3.5" />
            {showSourceMap ? "Hide Source Map" : "Show Source Map"}
          </button>
        ) : null}
      </div>

      {/* Filter Tabs */}
      <div
        role="tablist"
        aria-label="Filter Evidence"
        className="relative z-20 mt-4 flex flex-wrap gap-2"
      >
        {filterTabs.map((tab) => {
          const active = activeFilter === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setActiveFilter(tab.id)}
              className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-medium transition ${
                active
                  ? "border-white/25 bg-white text-[#060608]"
                  : "border-white/[0.08] bg-[#060608] text-zinc-300 hover:border-white/20 hover:text-white"
              }`}
            >
              <span>{tab.label}</span>
              <span
                className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
                  active
                    ? "bg-[#060608]/15 text-[#060608]"
                    : "bg-white/[0.06] text-zinc-400"
                }`}
              >
                {tab.count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Source Map Top Nodes (only shown when user toggles "Show Source Map") */}
      {showSourceMap && activeFilter !== "sources" && sources.length > 0 ? (
        <div className="relative z-20 mt-5 rounded-xl border border-white/[0.07] bg-[#060608]/80 p-3.5">
          <div className="mb-2 text-[11px] text-zinc-500">
            Hover a source pill or evidence card to trace quote provenance:
          </div>
          <div className="flex flex-wrap gap-2">
            {sources.map((src) => {
              const isOk = src.fetch_status === "ok";
              return (
                <a
                  key={src.source_id}
                  ref={(el) => {
                    if (el) sourceNodeRefs.current[src.source_id] = el;
                  }}
                  href={src.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onMouseEnter={() => setHoveredSourceId(src.source_id)}
                  onMouseLeave={() => setHoveredSourceId(null)}
                  className="inline-flex max-w-[240px] items-center gap-2 rounded-lg border border-white/10 bg-[#0d0e12] px-2.5 py-1.5 text-xs text-zinc-300 transition hover:border-white/30 hover:text-white"
                >
                  <span
                    className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                      isOk ? "bg-emerald-400" : "bg-zinc-500"
                    }`}
                  />
                  <span className="font-mono text-[11px] font-medium text-white">
                    {src.source_id}
                  </span>
                  <span className="truncate text-[11px] text-zinc-400">
                    {src.domain || src.title}
                  </span>
                </a>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Plain-English Post-Verdict Counterfactual Banner */}
      {canInteractCounterfactual &&
      exhibits.length > 0 &&
      activeFilter !== "sources" ? (
        <div className="relative z-20 mt-5 space-y-2 rounded-xl border border-white/[0.08] bg-[#060608] px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs leading-relaxed text-zinc-300">
              Test how fragile this verdict is: remove any verified proof or let
              a caught lie slide to make the 3 AI models re-vote live.
            </p>

            <div className="flex flex-wrap items-center gap-2">
              {isReVoting ? (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.06] px-2.5 py-1 text-[11px] text-white">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  3 AI models re-voting...
                </span>
              ) : null}

              {hasCounterfactualEdits ? (
                <button
                  type="button"
                  disabled={isReVoting}
                  onClick={onResetCounterfactuals}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-[#060608] transition hover:bg-zinc-200 disabled:opacity-50"
                >
                  <RotateCcw className="h-3 w-3" />
                  Reset to Original
                </button>
              ) : null}
            </div>
          </div>

          {counterfactualError ? (
            <div className="flex items-center gap-2 rounded-lg border border-red-500/35 bg-red-950/30 px-3 py-2 text-xs text-red-200">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-red-400" />
              <span>{counterfactualError}</span>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* TAB CONTENT: Sources List OR Evidence Cards */}
      <div className="relative z-20 mt-6">
        {activeFilter === "sources" ? (
          sources.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/10 bg-[#060608]/50 p-8 text-center text-sm text-zinc-500">
              {status === "streaming"
                ? "Finding live web sources..."
                : "No sources collected yet."}
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {sources.map((src) => {
                const stMeta = formatSourceStatusPlain(src.fetch_status);
                const isOwnCitation = src.origin === "chatbot_citation";
                return (
                  <a
                    key={src.source_id}
                    href={src.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="group flex items-start justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#060608] p-4 transition hover:border-white/25"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-medium text-white">
                          {src.source_id}
                        </span>
                        <span
                          className={`rounded border px-2 py-0.5 text-[11px] ${stMeta.cls}`}
                        >
                          {stMeta.label}
                        </span>
                        {isOwnCitation ? (
                          <span className="rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200">
                            Chatbot’s Own Citation
                          </span>
                        ) : null}
                      </div>
                      <div className="mt-1.5 truncate text-sm font-medium text-zinc-200 group-hover:text-white">
                        {src.title || src.domain}
                      </div>
                      <div className="mt-0.5 truncate font-mono text-xs text-zinc-500">
                        {src.url}
                      </div>
                    </div>
                    <ArrowUpRight className="mt-0.5 h-4 w-4 shrink-0 text-zinc-500 transition group-hover:text-white" />
                  </a>
                );
              })}
            </div>
          )
        ) : displayedExhibits.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/10 bg-[#060608]/50 p-10 text-center">
            <p className="text-sm text-zinc-300">
              {status === "streaming"
                ? "Fact-checking quotes submitted by both AI lawyers..."
                : activeFilter === "perjury"
                ? "No fake or cropped quotes caught in this trial."
                : "No evidence items in this filter."}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {displayedExhibits.map((ex) => {
              const tier = ex.bailiff?.tier || "ADMITTED";
              const fuzzyScore = Number(ex.bailiff?.fuzzy_match_score ?? 0);
              const meta = getPlainBailiffMeta(tier, fuzzyScore);
              const isProsecution = ex.side === "prosecution";
              const isReinstatable = REINSTATABLE_TIERS.has(tier);
              const isPulled = removedSet.has(ex.exhibit_id);
              const isReinstated = reinstatedSet.has(ex.exhibit_id);
              const awardedBadge = exhibitBadges?.[ex.exhibit_id];

              let cardBorder = meta.cardBorderCls;
              let cardSurface = "bg-[#060608]";
              if (isPulled) {
                cardBorder = "border-dashed border-white/15 opacity-55";
              } else if (isReinstated) {
                cardBorder = "border-amber-400/55";
                cardSurface = "bg-amber-950/10";
              }

              return (
                <article
                  key={ex.exhibit_id}
                  onMouseEnter={() => onHoverExhibit?.(ex.exhibit_id)}
                  onMouseLeave={() => onHoverExhibit?.(null)}
                  className={`animate-exhibit-enter relative flex flex-col justify-between rounded-2xl border p-5 transition hover:border-white/25 ${cardBorder} ${cardSurface}`}
                >
                  {/* Anchor pin when Show Source Map is active */}
                  {showSourceMap ? (
                    <div
                      ref={(el) => {
                        if (el) exhibitPinRefs.current[ex.exhibit_id] = el;
                      }}
                      className="pointer-events-none absolute -top-1.5 left-1/2 h-2.5 w-2.5 -translate-x-1/2 rounded-full border border-[#0d0e12] bg-white/70"
                    />
                  ) : null}

                  <div>
                    {/* Plain-English Status Badge + Match Score */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium ${meta.pillCls}`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${meta.dotCls}`}
                        />
                        {meta.label}
                      </span>

                      <span className="font-mono text-[11px] text-zinc-500">
                        {ex.exhibit_id} · {ex.source_id}
                      </span>
                    </div>

                    {/* Plain Side + Match Subtitle */}
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-zinc-400">
                      <span className="inline-flex items-center gap-1.5 font-medium text-zinc-300">
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            isProsecution ? "bg-red-500" : "bg-emerald-500"
                          }`}
                        />
                        {isProsecution
                          ? "Prosecution (arguing false)"
                          : "Defence (arguing true)"}
                      </span>
                      <span className="text-zinc-600">·</span>
                      <span>{meta.matchText}</span>
                    </div>

                    {/* Simulation State Pills */}
                    {isPulled ? (
                      <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-md border border-amber-500/35 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-200">
                        <MinusCircle className="h-3.5 w-3.5" />
                        Removed for What-If Re-Vote
                      </div>
                    ) : null}
                    {isReinstated ? (
                      <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-md border border-amber-400/50 bg-amber-500/20 px-2.5 py-1 text-xs text-amber-100">
                        <Sparkles className="h-3.5 w-3.5" />
                        Simulated: Letting This Lie Slide
                      </div>
                    ) : null}

                    {/* Discovered Plain-English Keystone / Verdict-Saving Badges */}
                    {awardedBadge === "KEYSTONE_EVIDENCE" ? (
                      <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-amber-400/45 bg-amber-500/10 px-3 py-2 text-xs">
                        <span className="inline-flex items-center gap-1.5 font-medium text-amber-200">
                          <KeyRound className="h-3.5 w-3.5 text-amber-300" />
                          Keystone Proof
                        </span>
                        <span className="text-amber-200/80">
                          Removing this flipped the verdict
                        </span>
                      </div>
                    ) : awardedBadge === "VERDICT_SAVING_OBJECTION" ? (
                      <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-emerald-400/45 bg-emerald-500/10 px-3 py-2 text-xs">
                        <span className="inline-flex items-center gap-1.5 font-medium text-emerald-200">
                          <ShieldCheck className="h-3.5 w-3.5 text-emerald-300" />
                          Verdict-Saving Catch
                        </span>
                        <span className="text-emerald-200/80">
                          Catching this lie saved the verdict
                        </span>
                      </div>
                    ) : null}

                    {/* Lawyer Claim */}
                    <p className="mt-3.5 text-sm leading-relaxed text-white">
                      {ex.argument}
                    </p>

                    {/* Submitted Quote */}
                    <blockquote
                      className={`mt-3 rounded-xl border px-3.5 py-2.5 font-mono text-xs leading-relaxed ${
                        isReinstated
                          ? "border-amber-400/35 bg-amber-950/20 text-amber-100"
                          : ex.is_struck
                          ? "border-red-500/20 bg-red-950/15 text-zinc-500 line-through decoration-red-500/60"
                          : "border-white/[0.07] bg-[#0d0e12] text-zinc-300"
                      }`}
                    >
                      &ldquo;{ex.quote}&rdquo;
                    </blockquote>

                    {/* Plain Explanation from Bailiff */}
                    {ex.bailiff?.rationale ? (
                      <p
                        className={`mt-3 text-xs leading-relaxed ${
                          meta.isPerjury ? "text-zinc-300" : "text-zinc-500"
                        }`}
                      >
                        {ex.bailiff.rationale}
                      </p>
                    ) : null}
                  </div>

                  {/* Card Actions Footer */}
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      {meta.isContextCut ? (
                        <button
                          type="button"
                          onClick={() => onInspectExhibit?.(ex)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-red-500/45 bg-red-500/15 px-3 py-1.5 text-xs font-medium text-red-100 transition hover:bg-red-500/25"
                        >
                          <ScanSearch className="h-3.5 w-3.5" />
                          See Cropped Context
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onInspectExhibit?.(ex)}
                          className="inline-flex items-center gap-1 text-xs text-zinc-400 transition hover:text-white"
                        >
                          <ScanSearch className="h-3.5 w-3.5" />
                          Inspect Check
                        </button>
                      )}

                      {canInteractCounterfactual && isReinstatable ? (
                        <button
                          type="button"
                          disabled={isReVoting}
                          onClick={() =>
                            onToggleReinstateExhibit?.(ex.exhibit_id)
                          }
                          className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
                            isReinstated
                              ? "border-amber-400/60 bg-amber-500/20 text-amber-100 hover:bg-amber-500/30"
                              : "border-white/12 bg-white/[0.04] text-zinc-200 hover:border-white/30 hover:text-white"
                          }`}
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          {isReinstated
                            ? "Strike Lie Again"
                            : "What If This Lie Passed?"}
                        </button>
                      ) : null}
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5">
                      {canInteractCounterfactual && ex.is_admitted ? (
                        <button
                          type="button"
                          disabled={isReVoting}
                          onClick={() => onTogglePullExhibit?.(ex.exhibit_id)}
                          className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
                            isPulled
                              ? "border-white bg-white text-[#060608] hover:bg-zinc-200"
                              : "border-white/12 bg-white/[0.04] text-zinc-200 hover:border-white/30 hover:text-white"
                          }`}
                        >
                          {isPulled ? (
                            <>
                              <RotateCcw className="h-3 w-3" />
                              Restore Proof
                            </>
                          ) : (
                            <>
                              <MinusCircle className="h-3 w-3" />
                              Remove &amp; Re-Vote
                            </>
                          )}
                        </button>
                      ) : null}

                      {ex.source_url ? (
                        <a
                          href={ex.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-0.5 text-xs text-zinc-500 transition hover:text-white"
                          title={ex.source_title || ex.source_url}
                        >
                          Source
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        </a>
                      ) : null}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Bottom Automatic Fragility Stress Test Action */}
      {canInteractCounterfactual && exhibits.length > 0 ? (
        <div className="relative z-20 mt-6 border-t border-white/[0.07] pt-6">
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-white/[0.08] bg-[#060608] p-5">
            <div>
              <h3 className="text-sm font-medium text-white">
                Automatic Fragility Stress Test
              </h3>
              <p className="mt-0.5 text-xs text-zinc-400">
                Tests removing each verified quote one by one (and letting
                caught lies pass) to see if the verdict holds or collapses.
              </p>
            </div>

            <button
              type="button"
              onClick={onRunStressTest}
              disabled={isStressTesting || isReVoting}
              className="inline-flex items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-medium text-[#060608] transition hover:bg-zinc-200 disabled:cursor-not-allowed disabled:bg-white/15 disabled:text-zinc-500"
            >
              {isStressTesting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Testing verdict fragility...
                </>
              ) : stressTestResult ? (
                "Re-Run Automatic Fragility Stress Test"
              ) : (
                "Run Automatic Fragility Stress Test"
              )}
            </button>
          </div>

          {stressTestResult ? (
            <div
              className={`mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3.5 ${
                isFragile
                  ? "border-amber-500/40 bg-amber-500/[0.06]"
                  : "border-emerald-500/35 bg-emerald-500/[0.05]"
              }`}
            >
              <div className="flex items-center gap-3">
                {isFragile ? (
                  <ShieldAlert className="h-5 w-5 shrink-0 text-amber-400" />
                ) : (
                  <ShieldCheck className="h-5 w-5 shrink-0 text-emerald-400" />
                )}
                <div>
                  <div
                    className={`text-xs font-semibold uppercase tracking-wider ${
                      isFragile ? "text-amber-200" : "text-emerald-300"
                    }`}
                  >
                    {isFragile
                      ? "FRAGILE — DEPENDS ON 1 SOURCE"
                      : "ROBUST VERDICT"}
                  </div>
                  <p className="mt-0.5 text-xs text-zinc-300">
                    {isFragile
                      ? `Removing ${stressTestResult.keystone_exhibit_ids.join(
                          ", "
                        )} flips the jury's verdict.`
                      : "The verdict held steady across every single-proof removal test."}
                    {stressTestResult.verdict_saving_objection_ids?.length > 0
                      ? ` Catching ${stressTestResult.verdict_saving_objection_ids.join(
                          ", "
                        )} saved the jury from a false verdict.`
                      : ""}
                  </p>
                </div>
              </div>

              <span className="rounded-lg border border-white/10 bg-white/[0.04] px-2.5 py-1 font-mono text-[11px] text-zinc-300">
                {stressTestResult.results?.length || 0} What-Ifs Tested
              </span>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
