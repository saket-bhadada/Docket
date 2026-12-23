import React from "react";
import {
  CheckCircle2,
  Clock,
  Gavel,
  HelpCircle,
  Loader2,
  Scale,
  Users,
  XCircle,
} from "lucide-react";

const JURY_SEAT_ORDER = ["juror_1", "juror_2", "juror_3"];

function verdictStyle(verdict) {
  switch (verdict) {
    case "SUPPORTED":
      return {
        border: "border-emerald-500/45",
        bg: "bg-emerald-950/20",
        pill: "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40",
        headline: "text-emerald-300",
        Icon: CheckCircle2,
      };
    case "REFUTED":
      return {
        border: "border-red-500/45",
        bg: "bg-red-950/20",
        pill: "bg-red-500/20 text-red-300 ring-1 ring-red-500/40",
        headline: "text-red-300",
        Icon: XCircle,
      };
    case "HUNG_JURY":
    case "UNVERIFIABLE":
    default:
      return {
        border: "border-amber-500/45",
        bg: "bg-amber-950/20",
        pill: "bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40",
        headline: "text-amber-300",
        Icon: HelpCircle,
      };
  }
}

function consensusLabel(consensus) {
  if (consensus === "HUNG_JURY") return "HUNG JURY";
  if (consensus === "SPLIT") return "SPLIT DECISION (2–1)";
  if (consensus === "UNANIMOUS") return "UNANIMOUS (3–0)";
  return consensus || "DELIBERATING";
}

export default function VerdictBannerStub({
  jurorVotes = [],
  ruling = null,
  activePhase = "idle",
  totalDurationMs = null,
  onHoverExhibit,
  phase6ControlsSlot = null, // Clean slot for Phase 6 Collapse-the-Case & Stress Test controls
}) {
  const showPanel =
    activePhase === "deliberation" ||
    jurorVotes.length > 0 ||
    Boolean(ruling);

  if (!showPanel) return null;

  const votesBySeat = Object.fromEntries(
    jurorVotes.map((v) => [v.juror_id, v])
  );
  const finalStyle = verdictStyle(ruling?.final_verdict);
  const FinalIcon = finalStyle.Icon;

  return (
    <section
      aria-label="Blind 3-Model Jury Deliberation and Verdict"
      className="space-y-4 rounded-xl border border-court-border bg-court-panel/95 p-4 shadow-2xl sm:p-5"
    >
      {/* Final Consensus Verdict Banner */}
      {ruling ? (
        <div
          className={`rounded-xl border p-4 sm:p-5 ${finalStyle.border} ${finalStyle.bg}`}
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-start gap-3.5">
              <div className="rounded-xl bg-court-bg/80 p-2.5 ring-1 ring-court-border">
                <FinalIcon className={`h-7 w-7 ${finalStyle.headline}`} />
              </div>

              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded bg-court-bg/80 px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wider text-amber-300 ring-1 ring-amber-500/30">
                    <Gavel className="h-3 w-3" />
                    {consensusLabel(ruling.consensus)}
                  </span>

                  <span className="font-mono text-xs text-slate-300">
                    Avg Confidence{" "}
                    <strong className="text-white">
                      {(Number(ruling.avg_confidence ?? 0) * 100).toFixed(0)}%
                    </strong>
                  </span>

                  <span className="font-mono text-xs text-slate-400">
                    · Final Meter{" "}
                    <strong className="text-slate-200">
                      {Number(ruling.final_meter_score ?? 50).toFixed(1)}
                    </strong>
                  </span>

                  {typeof totalDurationMs === "number" ? (
                    <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-400">
                      · <Clock className="h-3 w-3" />
                      {(totalDurationMs / 1000).toFixed(1)}s
                    </span>
                  ) : null}
                </div>

                <h2
                  className={`mt-1.5 font-display text-2xl font-extrabold tracking-wide sm:text-3xl ${finalStyle.headline}`}
                >
                  VERDICT:{" "}
                  {ruling.final_verdict === "HUNG_JURY"
                    ? "HUNG JURY"
                    : ruling.final_verdict}
                </h2>

                {ruling.contradiction_summary ? (
                  <p className="mt-1.5 max-w-3xl text-xs leading-relaxed text-slate-300">
                    {ruling.contradiction_summary}
                  </p>
                ) : null}
              </div>
            </div>

            {phase6ControlsSlot ? <div>{phase6ControlsSlot}</div> : null}
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <Loader2 className="h-4 w-4 animate-spin text-amber-400" />
            <span className="font-display text-sm font-bold text-amber-100">
              Blind 3-Model Jury Deliberating on Surviving Admitted Exhibits...
            </span>
          </div>
          <span className="font-mono text-xs text-amber-300">
            {jurorVotes.length} / 3 Votes Cast
          </span>
        </div>
      )}

      {/* 3 Blind Juror Cards */}
      <div>
        <div className="mb-2.5 flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-bold uppercase tracking-wider text-slate-400">
            <Users className="h-3.5 w-3.5 text-amber-400" />
            Blind Cross-Family Jury Panel (Struck Exhibits Sealed from Jurors)
          </span>
          <span className="inline-flex items-center gap-1 font-mono text-[10px] text-slate-500">
            <Scale className="h-3 w-3" />3 Independent Model Families
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {JURY_SEAT_ORDER.map((seatId, index) => {
            const vote = votesBySeat[seatId];
            if (!vote) {
              return (
                <div
                  key={seatId}
                  className="flex min-h-[136px] flex-col justify-center rounded-xl border border-dashed border-court-border bg-court-bg/60 p-4"
                >
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-400" />
                    <span className="font-mono uppercase">
                      Juror #{index + 1} reviewing record...
                    </span>
                  </div>
                </div>
              );
            }

            const vStyle = verdictStyle(vote.verdict);
            const VoteIcon = vStyle.Icon;

            return (
              <article
                key={vote.juror_id}
                className="flex flex-col justify-between rounded-xl border border-court-border bg-court-bg/85 p-3.5"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        Juror #{index + 1} · {vote.model_family}
                      </div>
                      <div
                        className="mt-0.5 truncate font-mono text-[11px] text-slate-500"
                        title={vote.model_id}
                      >
                        {vote.model_id}
                      </div>
                    </div>

                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-bold uppercase ${vStyle.pill}`}
                    >
                      <VoteIcon className="h-3 w-3" />
                      {vote.verdict}
                    </span>
                  </div>

                  <p className="mt-2.5 text-xs leading-relaxed text-slate-200">
                    {vote.one_line_reasoning}
                  </p>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-court-border/70 pt-2">
                  <span className="font-mono text-[10px] text-slate-400">
                    Confidence{" "}
                    <strong className="text-slate-200">
                      {(Number(vote.confidence ?? 0) * 100).toFixed(0)}%
                    </strong>
                  </span>

                  {Array.isArray(vote.decisive_exhibit_ids) &&
                  vote.decisive_exhibit_ids.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-1">
                      {vote.decisive_exhibit_ids.map((eid) => (
                        <button
                          key={eid}
                          type="button"
                          onMouseEnter={() => onHoverExhibit?.(eid)}
                          onMouseLeave={() => onHoverExhibit?.(null)}
                          className="rounded bg-court-elevated px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-300 ring-1 ring-court-border transition hover:ring-amber-400/60"
                          title={`Highlight decisive exhibit ${eid}`}
                        >
                          {eid}
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
}
