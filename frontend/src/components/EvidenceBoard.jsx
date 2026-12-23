import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  AlertOctagon,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ExternalLink,
  FileSearch,
  Layers,
  Lock,
  ScanSearch,
} from "lucide-react";

function getTierVisuals(tier) {
  switch (tier) {
    case "ADMITTED":
      return {
        borderCls: "border-l-4 border-l-emerald-500 border-court-border",
        bgCls: "bg-court-bg/85",
        badgeCls:
          "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/35",
        badgeText: "ADMITTED",
        stroke: "#10b981",
        dash: "none",
        pinCls: "bg-emerald-400 ring-emerald-500/40",
        Icon: CheckCircle2,
      };

    case "PERJURY_OVERREACH":
    case "CONTESTED":
      return {
        borderCls: "border-l-4 border-l-amber-500 border-amber-500/30",
        bgCls: "bg-amber-950/10",
        badgeCls: "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/40",
        badgeText: "CONTESTED (-10%)",
        stroke: "#f59e0b",
        dash: "6 4",
        pinCls: "bg-amber-400 ring-amber-500/40",
        Icon: AlertTriangle,
      };

    case "PERJURY_CONTEXT_AMPUTATION":
      return {
        borderCls: "border-l-4 border-l-red-500 border-red-500/35",
        bgCls: "bg-red-950/15",
        badgeCls:
          "struck-stamp-badge bg-red-500/20 text-red-200 ring-1 ring-red-500/50",
        badgeText: "STRUCK — CONTEXT AMPUTATION (-20%)",
        stroke: "#ef4444",
        dash: "3 4",
        pinCls: "bg-red-500 ring-red-500/40",
        Icon: AlertOctagon,
      };

    case "PERJURY_FABRICATED":
      return {
        borderCls: "border-l-4 border-l-red-500 border-red-500/35",
        bgCls: "bg-red-950/15",
        badgeCls:
          "struck-stamp-badge bg-red-500/20 text-red-200 ring-1 ring-red-500/50",
        badgeText: "STRUCK — FABRICATED (-25%)",
        stroke: "#ef4444",
        dash: "3 4",
        pinCls: "bg-red-500 ring-red-500/40",
        Icon: AlertOctagon,
      };

    case "INADMISSIBLE_UNREACHABLE":
    default:
      return {
        borderCls: "border-l-4 border-l-slate-500 border-court-border",
        bgCls: "bg-slate-900/40",
        badgeCls: "bg-slate-700/40 text-slate-300 ring-1 ring-slate-600/50",
        badgeText: "INADMISSIBLE (0% Penalty)",
        stroke: "#64748b",
        dash: "2 5",
        pinCls: "bg-slate-400 ring-slate-500/40",
        Icon: Lock,
      };
  }
}

export default function EvidenceBoard({
  sources = [],
  exhibits = [],
  totalSourceChars = 0,
  status = "idle",
  hoveredExhibitId = null,
  onHoverExhibit,
  onInspectExhibit,
  exhibitBadges = {},
  renderExhibitActions = null, // Phase 6 slot for Pull Exhibit / What If Lie Passed buttons
}) {
  const boardRef = useRef(null);
  const sourceNodeRefs = useRef({});
  const exhibitPinRefs = useRef({});

  const [hoveredSourceId, setHoveredSourceId] = useState(null);
  const [svgSize, setSvgSize] = useState({ width: 0, height: 0 });
  const [threads, setThreads] = useState([]);

  const recomputeThreads = useCallback(() => {
    const boardEl = boardRef.current;
    if (!boardEl) return;

    const boardRect = boardEl.getBoundingClientRect();
    if (boardRect.width === 0 || boardRect.height === 0) return;

    setSvgSize({
      width: boardEl.offsetWidth,
      height: boardEl.offsetHeight,
    });

    const nextThreads = [];
    for (const ex of exhibits) {
      const srcEl = sourceNodeRefs.current[ex.source_id];
      const pinEl = exhibitPinRefs.current[ex.exhibit_id];
      if (!srcEl || !pinEl) continue;

      const srcRect = srcEl.getBoundingClientRect();
      const pinRect = pinEl.getBoundingClientRect();

      const x1 = srcRect.left - boardRect.left + srcRect.width / 2;
      const y1 = srcRect.bottom - boardRect.top;
      const x2 = pinRect.left - boardRect.left + pinRect.width / 2;
      const y2 = pinRect.top - boardRect.top + pinRect.height / 2;

      const dy = Math.max(30, Math.abs(y2 - y1) * 0.45);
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
        x1,
        y1,
        x2,
        y2,
      });
    }
    setThreads(nextThreads);
  }, [exhibits]);

  useLayoutEffect(() => {
    recomputeThreads();
    const raf = requestAnimationFrame(recomputeThreads);
    const settleTimer = setTimeout(recomputeThreads, 300);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(settleTimer);
    };
  }, [sources, exhibits, hoveredExhibitId, recomputeThreads]);

  useEffect(() => {
    const boardEl = boardRef.current;
    if (!boardEl) return undefined;

    let observer = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        recomputeThreads();
      });
      observer.observe(boardEl);
    }
    window.addEventListener("resize", recomputeThreads);

    return () => {
      if (observer) observer.disconnect();
      window.removeEventListener("resize", recomputeThreads);
    };
  }, [recomputeThreads]);

  const hasActiveFilter = Boolean(hoveredExhibitId || hoveredSourceId);

  return (
    <section
      ref={boardRef}
      aria-label="Central Evidence Board"
      className="relative flex min-h-[540px] flex-col rounded-xl border border-court-border bg-court-panel/90 p-4 shadow-xl sm:p-5"
    >
      {/* Dynamic SVG Provenance Thread Layer */}
      {threads.length > 0 && svgSize.width > 0 ? (
        <svg
          width={svgSize.width}
          height={svgSize.height}
          className="pointer-events-none absolute inset-0 z-10 overflow-visible"
          aria-hidden="true"
        >
          {threads.map((t) => {
            const visuals = getTierVisuals(t.tier);
            const isHighlighted =
              hoveredExhibitId === t.exhibitId ||
              hoveredSourceId === t.sourceId;
            const opacity = !hasActiveFilter
              ? 0.34
              : isHighlighted
              ? 0.95
              : 0.08;
            const strokeWidth = isHighlighted ? 2.4 : 1.35;

            return (
              <g key={t.id}>
                <path
                  d={t.d}
                  fill="none"
                  stroke={visuals.stroke}
                  strokeWidth={strokeWidth}
                  strokeDasharray={
                    visuals.dash === "none" ? undefined : visuals.dash
                  }
                  strokeLinecap="round"
                  style={{
                    opacity,
                    transition: "opacity 180ms ease, stroke-width 180ms ease",
                  }}
                />
                {isHighlighted ? (
                  <>
                    <circle
                      cx={t.x1}
                      cy={t.y1}
                      r={3.2}
                      fill={visuals.stroke}
                    />
                    <circle
                      cx={t.x2}
                      cy={t.y2}
                      r={3.2}
                      fill={visuals.stroke}
                    />
                  </>
                ) : null}
              </g>
            );
          })}
        </svg>
      ) : null}

      {/* Board Header */}
      <div className="relative z-20 flex flex-wrap items-center justify-between gap-2 border-b border-court-border pb-3">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-amber-400" />
          <h2 className="font-display text-base font-bold tracking-wide text-slate-100">
            Forensic Evidence Board
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
          <span>{sources.length} Docket Sources</span>
          {totalSourceChars > 0 ? (
            <span className="text-slate-500">
              ({(totalSourceChars / 1000).toFixed(1)}k chars indexed)
            </span>
          ) : null}
          <span className="text-slate-600">·</span>
          <span>{exhibits.length} Audited Exhibits</span>
        </div>
      </div>

      {/* Top Strip: Discovery Docket Source Pills */}
      <div className="relative z-20 mt-3.5">
        <div className="mb-2 flex items-center justify-between">
          <span className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
            Discovery Docket Nodes (Hover to trace provenance · Click to open source)
          </span>
        </div>

        {sources.length === 0 ? (
          <div className="rounded-lg border border-dashed border-court-border bg-court-bg/50 px-4 py-3 text-xs text-slate-500">
            {status === "streaming"
              ? "Retrieving and extracting full-text primary sources..."
              : "Convene a live trial or select an Instant Case File above to populate the Discovery Docket."}
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {sources.map((src) => {
              const isOk = src.fetch_status === "ok";
              const isCitation = src.origin === "chatbot_citation";
              const connectedHovered =
                hoveredSourceId === src.source_id ||
                (hoveredExhibitId &&
                  exhibits.some(
                    (e) =>
                      e.exhibit_id === hoveredExhibitId &&
                      e.source_id === src.source_id
                  ));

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
                  title={`${src.title}\n${src.url} (${src.fetch_status})`}
                  className={`group inline-flex max-w-[260px] items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition ${
                    connectedHovered
                      ? "border-amber-400/70 bg-court-elevated shadow-amber-glow"
                      : "border-court-border bg-court-bg/90 hover:border-slate-600 hover:bg-court-elevated"
                  }`}
                >
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${
                      isOk ? "bg-emerald-400" : "bg-slate-500"
                    }`}
                  />
                  <span className="shrink-0 font-mono text-[11px] font-bold text-slate-200">
                    {src.source_id}
                  </span>

                  <span className="truncate text-[11px] text-slate-300">
                    {src.domain || src.title}
                  </span>

                  {isCitation ? (
                    <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-red-500/15 px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-red-300 ring-1 ring-red-500/35">
                      <Bot className="h-2.5 w-2.5" />
                      Chatbot Citation
                    </span>
                  ) : null}

                  {!isOk ? (
                    <span className="shrink-0 rounded bg-slate-800 px-1 py-0.5 font-mono text-[9px] uppercase text-slate-400">
                      {src.fetch_status}
                    </span>
                  ) : null}

                  <ExternalLink className="h-3 w-3 shrink-0 text-slate-500 opacity-75 group-hover:text-amber-300" />
                </a>
              );
            })}
          </div>
        )}
      </div>

      {/* Exhibit Card Grid (with top clearance channel so SVG threads arc cleanly) */}
      <div className="relative z-20 mt-7 flex-1">
        {exhibits.length === 0 ? (
          <div className="flex h-64 flex-col items-center justify-center rounded-xl border border-dashed border-court-border bg-court-bg/40 p-6 text-center">
            <FileSearch className="h-9 w-9 text-slate-600" />
            <p className="mt-3 font-display text-base font-semibold text-slate-300">
              {status === "streaming"
                ? "Bailiff Standing By for Exhibit Verification"
                : "Courtroom Evidence Record Empty"}
            </p>
            <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-500">
              Every quote submitted by Prosecution and Defence is deterministically
              fuzzy-matched against primary sources and audited across a ±500-character
              context window before reaching the Blind 3-Model Jury.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {exhibits.map((ex) => {
              const tier = ex.bailiff?.tier || "ADMITTED";
              const visuals = getTierVisuals(tier);
              const TierIcon = visuals.Icon;
              const isProsecution = ex.side === "prosecution";
              const isAmputation = tier === "PERJURY_CONTEXT_AMPUTATION";
              const isHighlighted =
                hoveredExhibitId === ex.exhibit_id ||
                hoveredSourceId === ex.source_id;
              const badgeFromPhase6 = exhibitBadges?.[ex.exhibit_id];
              const fuzzyScore = Number(ex.bailiff?.fuzzy_match_score ?? 0);

              return (
                <article
                  key={ex.exhibit_id}
                  onMouseEnter={() => onHoverExhibit?.(ex.exhibit_id)}
                  onMouseLeave={() => onHoverExhibit?.(null)}
                  className={`animate-exhibit-enter relative flex flex-col justify-between rounded-xl border p-4 transition ${
                    visuals.borderCls
                  } ${visuals.bgCls} ${
                    isHighlighted
                      ? "ring-1 ring-amber-400/60 shadow-lg"
                      : "hover:border-slate-600"
                  }`}
                >
                  {/* Top SVG Thread Anchor Pin */}
                  <div
                    ref={(el) => {
                      if (el) exhibitPinRefs.current[ex.exhibit_id] = el;
                    }}
                    className={`pointer-events-none absolute -top-1.5 left-1/2 h-3 w-3 -translate-x-1/2 rounded-full border-2 border-court-panel ring-2 ${visuals.pinCls}`}
                  />

                  <div>
                    {/* Card Top Metadata Row */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-xs font-bold text-slate-100">
                          {ex.exhibit_id}
                        </span>
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                            isProsecution
                              ? "bg-red-500/15 text-red-300"
                              : "bg-emerald-500/15 text-emerald-300"
                          }`}
                        >
                          {isProsecution ? "Prosecution" : "Defence"}
                        </span>
                        <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-400">
                          {ex.round === "cross_exam" ? "Cross-Exam" : "Opening"}
                        </span>
                        <span className="rounded bg-court-elevated px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-300 ring-1 ring-court-border">
                          {ex.source_id}
                        </span>
                      </div>

                      {tier !== "INADMISSIBLE_UNREACHABLE" ? (
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                            fuzzyScore >= 82
                              ? "bg-slate-800 text-emerald-300"
                              : "bg-red-500/20 text-red-300"
                          }`}
                          title="RapidFuzz verbatim partial_ratio match score"
                        >
                          Match {fuzzyScore.toFixed(1)}%
                        </span>
                      ) : null}
                    </div>

                    {/* Bailiff Verdict Stamp Row */}
                    <div className="mt-2.5 flex flex-wrap items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded px-2 py-0.5 font-mono text-[10px] font-bold uppercase ${visuals.badgeCls}`}
                      >
                        <TierIcon className="h-3 w-3" />
                        {visuals.badgeText}
                      </span>

                      {badgeFromPhase6 ? (
                        <span className="rounded bg-amber-500/20 px-2 py-0.5 font-mono text-[10px] font-bold uppercase text-amber-200 ring-1 ring-amber-400/40">
                          {badgeFromPhase6}
                        </span>
                      ) : null}
                    </div>

                    {/* Counsel Argument */}
                    <p className="mt-2.5 text-xs font-medium leading-relaxed text-slate-100">
                      {ex.argument}
                    </p>

                    {/* Verbatim Quote Block */}
                    <blockquote
                      className={`mt-2.5 rounded-lg border px-3 py-2 font-mono text-[11px] leading-relaxed ${
                        ex.is_struck
                          ? "border-red-500/25 bg-red-950/20 text-slate-400 line-through decoration-red-500/60"
                          : "border-court-border bg-court-panel/80 text-slate-300"
                      }`}
                    >
                      “{ex.quote}”
                    </blockquote>

                    {/* Bailiff Rationale */}
                    {ex.bailiff?.rationale ? (
                      <p
                        className={`mt-2.5 text-[11px] leading-relaxed ${
                          tier === "ADMITTED"
                            ? "text-slate-400"
                            : tier === "PERJURY_OVERREACH"
                            ? "text-amber-200/90"
                            : tier === "INADMISSIBLE_UNREACHABLE"
                            ? "text-slate-400"
                            : "text-red-200/90"
                        }`}
                      >
                        <span className="font-mono font-semibold uppercase">
                          Bailiff:{" "}
                        </span>
                        {ex.bailiff.rationale}
                      </p>
                    ) : null}
                  </div>

                  {/* Card Footer: Context Diff CTA + Forensics Drawer Link + Phase 6 Slot */}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-court-border/70 pt-2.5">
                    {isAmputation ? (
                      <button
                        type="button"
                        onClick={() => onInspectExhibit?.(ex)}
                        className="inline-flex items-center gap-1.5 rounded-md border border-red-500/60 bg-red-500/20 px-3 py-1.5 font-mono text-[11px] font-bold uppercase tracking-wide text-red-100 shadow-crimson-glow transition hover:bg-red-500/30"
                      >
                        <ScanSearch className="h-3.5 w-3.5" />
                        Inspect ±500-Char Context Diff
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => onInspectExhibit?.(ex)}
                        className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-400 transition hover:text-amber-300"
                      >
                        <ScanSearch className="h-3.5 w-3.5" />
                        Bailiff Forensics
                      </button>
                    )}

                    <div className="flex items-center gap-2">
                      {renderExhibitActions ? renderExhibitActions(ex) : null}
                      {ex.source_url ? (
                        <a
                          href={ex.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-mono text-[10px] text-slate-500 transition hover:text-slate-200"
                          title={ex.source_title || ex.source_url}
                        >
                          Source
                          <ExternalLink className="h-2.5 w-2.5" />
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
    </section>
  );
}
