import React from "react";
import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  Flame,
  Lock,
  MessageSquareQuote,
  Shield,
  Swords,
} from "lucide-react";

function compactTierMeta(tier) {
  switch (tier) {
    case "ADMITTED":
      return {
        label: "ADMITTED",
        cls: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/35",
        Icon: CheckCircle2,
      };
    case "PERJURY_OVERREACH":
    case "CONTESTED":
      return {
        label: "CONTESTED -10%",
        cls: "bg-amber-500/15 text-amber-300 ring-amber-500/35",
        Icon: AlertTriangle,
      };
    case "PERJURY_CONTEXT_AMPUTATION":
      return {
        label: "STRUCK · AMPUTATION -20%",
        cls: "bg-red-500/20 text-red-300 ring-red-500/45",
        Icon: AlertOctagon,
      };
    case "PERJURY_FABRICATED":
      return {
        label: "STRUCK · FABRICATED -25%",
        cls: "bg-red-500/20 text-red-300 ring-red-500/45",
        Icon: AlertOctagon,
      };
    case "INADMISSIBLE_UNREACHABLE":
    default:
      return {
        label: "INADMISSIBLE 0%",
        cls: "bg-slate-700/40 text-slate-300 ring-slate-600/50",
        Icon: Lock,
      };
  }
}

export default function CounselColumn({
  side, // "prosecution" | "defence"
  mode = "claim",
  briefs = [],
  exhibits = [],
  isStreaming = false,
  activePhase = "idle",
  hoveredExhibitId = null,
  onHoverExhibit,
  onInspectExhibit,
}) {
  const isProsecution = side === "prosecution";
  const sideExhibits = exhibits.filter((ex) => ex.side === side);
  const openingBrief = briefs.find((b) => b.round === "opening");
  const crossBrief = briefs.find((b) => b.round === "cross_exam");

  const title = isProsecution ? "Prosecution" : "Defence";
  const mandate =
    mode === "chatbot_audit"
      ? isProsecution
        ? "Auditing & Indicting the Chatbot"
        : "AI Chatbot on the Stand"
      : isProsecution
      ? "Indicting the Claim"
      : "Defending the Claim";

  const accentBorder = isProsecution
    ? "border-red-500/30"
    : "border-emerald-500/30";
  const headerBadge = isProsecution
    ? "bg-red-500/15 text-red-300 ring-1 ring-red-500/35"
    : "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/35";

  return (
    <aside
      aria-label={`${title} Counsel Feed`}
      className={`flex h-full flex-col rounded-xl border ${accentBorder} bg-court-panel/90 p-4 shadow-lg`}
    >
      {/* Counsel Header */}
      <div className="border-b border-court-border pb-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className={`rounded-md p-1.5 ${headerBadge}`}>
              {isProsecution ? (
                <Flame className="h-4 w-4" />
              ) : (
                <Shield className="h-4 w-4" />
              )}
            </span>
            <div>
              <h2 className="font-display text-base font-bold tracking-wide text-slate-100">
                {title} Counsel
              </h2>
              <p className="text-xs text-slate-400">{mandate}</p>
            </div>
          </div>

          <span className="rounded bg-court-bg px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-400 ring-1 ring-court-border">
            {sideExhibits.length}{" "}
            {sideExhibits.length === 1 ? "Exhibit" : "Exhibits"}
          </span>
        </div>
      </div>

      {/* Briefs & Activity Feed */}
      <div className="mt-3.5 flex flex-1 flex-col gap-3">
        {/* Opening Brief Thesis */}
        <div className="rounded-lg border border-court-border bg-court-bg/75 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
              <MessageSquareQuote className="h-3.5 w-3.5 text-amber-400" />
              Opening Brief
            </span>
            {openingBrief ? (
              <span className="font-mono text-[10px] text-slate-500">
                {openingBrief.exhibit_count} filed
              </span>
            ) : null}
          </div>

          {openingBrief ? (
            <p className="mt-2 text-xs leading-relaxed text-slate-200">
              {openingBrief.thesis}
            </p>
          ) : isStreaming &&
            (activePhase === "discovery" || activePhase === "opening") ? (
            <p className="mt-2 animate-pulse text-xs italic text-slate-500">
              Drafting opening thesis from Discovery Docket...
            </p>
          ) : (
            <p className="mt-2 text-xs text-slate-500">
              Awaiting opening statement.
            </p>
          )}
        </div>

        {/* Cross-Examination Rebuttal */}
        {(crossBrief ||
          (isStreaming &&
            (activePhase === "cross_exam" || activePhase === "deliberation"))) && (
          <div className="rounded-lg border border-court-border bg-court-bg/75 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-bold uppercase tracking-wider text-amber-300">
                <Swords className="h-3.5 w-3.5 text-amber-400" />
                Cross-Exam Rebuttal
              </span>
              {crossBrief ? (
                <span className="font-mono text-[10px] text-slate-500">
                  {crossBrief.exhibit_count} filed
                </span>
              ) : null}
            </div>

            {crossBrief ? (
              <p className="mt-2 text-xs leading-relaxed text-slate-200">
                {crossBrief.thesis}
              </p>
            ) : (
              <p className="mt-2 animate-pulse text-xs italic text-slate-500">
                Preparing targeted rebuttal...
              </p>
            )}
          </div>
        )}

        {/* Compact Submitted Exhibits List */}
        <div className="mt-1 flex-1">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
              Filed Exhibits
            </span>
            {sideExhibits.length > 0 ? (
              <span className="font-mono text-[10px] text-slate-500">
                Click to inspect
              </span>
            ) : null}
          </div>

          {sideExhibits.length === 0 ? (
            <div className="rounded-lg border border-dashed border-court-border px-3 py-5 text-center text-xs text-slate-500">
              No exhibits audited yet.
            </div>
          ) : (
            <ul className="space-y-2">
              {sideExhibits.map((ex) => {
                const meta = compactTierMeta(ex.bailiff?.tier);
                const StatusIcon = meta.Icon;
                const isHovered = hoveredExhibitId === ex.exhibit_id;
                const delta = Number(ex.bailiff?.meter_delta ?? 0);

                return (
                  <li key={ex.exhibit_id}>
                    <button
                      type="button"
                      onMouseEnter={() => onHoverExhibit?.(ex.exhibit_id)}
                      onMouseLeave={() => onHoverExhibit?.(null)}
                      onClick={() => onInspectExhibit?.(ex)}
                      className={`w-full rounded-lg border p-2.5 text-left transition ${
                        isHovered
                          ? "border-amber-400/60 bg-court-elevated"
                          : "border-court-border bg-court-bg/70 hover:border-slate-600 hover:bg-court-elevated/70"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs font-bold text-slate-100">
                            {ex.exhibit_id}
                          </span>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                            {ex.source_id}
                          </span>
                        </div>

                        <span
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ring-1 ${meta.cls}`}
                        >
                          <StatusIcon className="h-2.5 w-2.5" />
                          {meta.label}
                        </span>
                      </div>

                      <p
                        className={`mt-1.5 line-clamp-2 text-xs ${
                          ex.is_struck
                            ? "text-slate-400 line-through decoration-red-500/60"
                            : "text-slate-300"
                        }`}
                      >
                        {ex.argument}
                      </p>

                      <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-slate-500">
                        <span>
                          {ex.round === "cross_exam" ? "Cross-Exam" : "Opening"}
                        </span>
                        <span>
                          Meter{" "}
                          {delta > 0 ? `+${delta.toFixed(1)}` : delta.toFixed(1)}
                        </span>
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </aside>
  );
}
