import React from "react";
import { AlertOctagon, AlertTriangle, CheckCircle2, Lock } from "lucide-react";

function compactTierMeta(tier) {
  switch (tier) {
    case "ADMITTED":
      return {
        label: "ADMITTED",
        cls: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
        Icon: CheckCircle2,
      };
    case "PERJURY_OVERREACH":
    case "CONTESTED":
      return {
        label: "CONTESTED -10%",
        cls: "border-amber-500/30 bg-amber-500/10 text-amber-300",
        Icon: AlertTriangle,
      };
    case "PERJURY_CONTEXT_AMPUTATION":
      return {
        label: "AMPUTATION -20%",
        cls: "border-red-500/40 bg-red-500/15 text-red-300",
        Icon: AlertOctagon,
      };
    case "PERJURY_FABRICATED":
      return {
        label: "FABRICATED -25%",
        cls: "border-red-500/40 bg-red-500/15 text-red-300",
        Icon: AlertOctagon,
      };
    case "INADMISSIBLE_UNREACHABLE":
    default:
      return {
        label: "UNREACHABLE 0%",
        cls: "border-white/10 bg-white/[0.04] text-zinc-400",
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
  const roleSubtitle =
    mode === "chatbot_audit"
      ? isProsecution
        ? "INDICTING CHATBOT"
        : "CHATBOT ON THE STAND"
      : isProsecution
      ? "INDICTING CLAIM"
      : "DEFENDING CLAIM";

  const dotCls = isProsecution ? "bg-red-500" : "bg-emerald-500";

  return (
    <aside
      aria-label={`${title} Counsel Feed`}
      className="vesper-glass flex h-full flex-col rounded-2xl p-4 shadow-glass-card sm:p-5"
    >
      {/* Minimalist Editorial Counsel Header */}
      <div className="border-b border-white/[0.08] pb-3.5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <span className={`h-2 w-2 rounded-full ${dotCls}`} />
              <h2 className="font-serif text-2xl italic leading-none text-white">
                {title}
              </h2>
            </div>
            <p className="mt-1.5 font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              {roleSubtitle}
            </p>
          </div>

          <span className="rounded-md border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
            {sideExhibits.length}{" "}
            {sideExhibits.length === 1 ? "Exhibit" : "Exhibits"}
          </span>
        </div>
      </div>

      {/* Briefs & Activity Feed */}
      <div className="mt-4 flex flex-1 flex-col gap-3">
        {/* Opening Brief Thesis */}
        <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              Opening Brief
            </span>
            {openingBrief ? (
              <span className="font-mono text-[10px] text-zinc-500">
                {openingBrief.exhibit_count} filed
              </span>
            ) : null}
          </div>

          {openingBrief ? (
            <p className="mt-2 text-xs leading-relaxed text-zinc-200">
              {openingBrief.thesis}
            </p>
          ) : isStreaming &&
            (activePhase === "discovery" || activePhase === "opening") ? (
            <p className="mt-2 animate-pulse text-xs italic text-zinc-500">
              Drafting opening thesis from Discovery Docket...
            </p>
          ) : (
            <p className="mt-2 text-xs text-zinc-600">
              Awaiting opening statement.
            </p>
          )}
        </div>

        {/* Cross-Examination Rebuttal */}
        {(crossBrief ||
          (isStreaming &&
            (activePhase === "cross_exam" || activePhase === "deliberation"))) && (
          <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-400">
                Cross-Examination
              </span>
              {crossBrief ? (
                <span className="font-mono text-[10px] text-zinc-500">
                  {crossBrief.exhibit_count} filed
                </span>
              ) : null}
            </div>

            {crossBrief ? (
              <p className="mt-2 text-xs leading-relaxed text-zinc-200">
                {crossBrief.thesis}
              </p>
            ) : (
              <p className="mt-2 animate-pulse text-xs italic text-zinc-500">
                Preparing targeted rebuttal...
              </p>
            )}
          </div>
        )}

        {/* Compact Submitted Exhibits List */}
        <div className="mt-1 flex-1">
          <div className="mb-2 flex items-center justify-between">
            <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
              Filed Exhibits
            </span>
            {sideExhibits.length > 0 ? (
              <span className="font-mono text-[10px] text-zinc-600">
                Inspect →
              </span>
            ) : null}
          </div>

          {sideExhibits.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/[0.08] px-3 py-6 text-center text-xs text-zinc-600">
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
                      className={`w-full rounded-xl border p-3 text-left transition ${
                        isHovered
                          ? "border-white/30 bg-white/[0.06]"
                          : "border-white/[0.07] bg-white/[0.02] hover:border-white/20 hover:bg-white/[0.04]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs font-medium text-white">
                            {ex.exhibit_id}
                          </span>
                          <span className="rounded border border-white/[0.08] bg-white/[0.03] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                            {ex.source_id}
                          </span>
                        </div>

                        <span
                          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[9px] font-medium uppercase ${meta.cls}`}
                        >
                          <StatusIcon className="h-2.5 w-2.5" />
                          {meta.label}
                        </span>
                      </div>

                      <p
                        className={`mt-2 line-clamp-2 text-xs leading-relaxed ${
                          ex.is_struck
                            ? "text-zinc-500 line-through decoration-red-500/60"
                            : "text-zinc-300"
                        }`}
                      >
                        {ex.argument}
                      </p>

                      <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-zinc-500">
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
