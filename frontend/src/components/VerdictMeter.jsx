import React from "react";
import {
  AlertOctagon,
  ArrowRight,
  CheckCircle2,
  Clock,
  HelpCircle,
  Info,
  Loader2,
  MessageSquareWarning,
  RotateCcw,
  Sparkles,
  XCircle,
} from "lucide-react";
import { getPlainVerdictMeta } from "../utils/plainLabels.js";

const JURY_SEATS = [
  { id: "juror_1", defaultFamily: "OpenAI GPT-OSS" },
  { id: "juror_2", defaultFamily: "Alibaba Qwen" },
  { id: "juror_3", defaultFamily: "Google Gemma" },
];

const CREDIBILITY_TOOLTIP =
  "Drops whenever a lawyer gets caught fabricating or cropping a quote";

function chipVoteMeta(verdict) {
  if (verdict === "SUPPORTED") {
    return {
      textCls: "text-emerald-300",
      dotCls: "bg-emerald-400",
      Icon: CheckCircle2,
    };
  }
  if (verdict === "REFUTED") {
    return {
      textCls: "text-red-300",
      dotCls: "bg-red-400",
      Icon: XCircle,
    };
  }
  return {
    textCls: "text-amber-200",
    dotCls: "bg-amber-400",
    Icon: HelpCircle,
  };
}

export default function VerdictMeter({
  meterScore = 50.0,
  originalMeterScore = null,
  ruling = null,
  originalRuling = null,
  jurorVotes = [],
  reVoteResult = null,
  isReVoting = false,
  credibility = {
    prosecution: 100,
    defence: 100,
    prosecution_strikes: 0,
    defence_strikes: 0,
  },
  totalDurationMs = null,
  status = "idle",
  onResetCounterfactuals,
  onOpenAgentRoom,
}) {
  const effectiveScore =
    typeof reVoteResult?.new_ruling?.final_meter_score === "number"
      ? reVoteResult.new_ruling.final_meter_score
      : meterScore;
  const clampedMeter = Math.max(0, Math.min(100, Number(effectiveScore) || 50));

  const hasOriginalLock =
    Boolean(reVoteResult) && typeof originalMeterScore === "number";
  const clampedOriginal = hasOriginalLock
    ? Math.max(0, Math.min(100, Number(originalMeterScore)))
    : null;
  const meterShift = reVoteResult
    ? Number(
        typeof reVoteResult.meter_shift === "number"
          ? reVoteResult.meter_shift
          : clampedOriginal !== null
          ? clampedMeter - clampedOriginal
          : 0
      )
    : 0;
  const shiftLabel =
    meterShift > 0 ? `+${meterShift.toFixed(1)}` : meterShift.toFixed(1);

  const prosCred = Math.max(
    0,
    Math.min(100, Number(credibility.prosecution ?? 100))
  );
  const defCred = Math.max(
    0,
    Math.min(100, Number(credibility.defence ?? 100))
  );

  const verdictMeta = getPlainVerdictMeta(ruling);
  const originalMeta = getPlainVerdictMeta(originalRuling);
  const votesBySeat = Object.fromEntries(
    (jurorVotes || []).map((v) => [v.juror_id, v])
  );

  return (
    <section
      aria-label="Verdict Summary and Meter"
      className={`rounded-2xl border bg-[#0d0e12] p-6 transition ${verdictMeta.cardBorderCls}`}
    >
      {/* Counterfactual Re-Vote Simulation Banner */}
      {reVoteResult ? (
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/35 bg-[#060608] px-4 py-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 font-medium text-amber-200">
              What-If Simulation
            </span>
            <span className="text-zinc-400">
              Original:{" "}
              <strong className="text-white">{originalMeta.shortVerdict}</strong>
            </span>
            <ArrowRight className="h-3.5 w-3.5 text-zinc-500" />
            <span className="text-zinc-400">
              Simulated:{" "}
              <strong className="text-amber-300">
                {verdictMeta.shortVerdict}
              </strong>
            </span>
            <span className="font-mono text-[11px] text-zinc-400">
              (Meter {shiftLabel})
            </span>
            {reVoteResult.verdict_flipped ? (
              <span className="inline-flex items-center gap-1 rounded-md border border-amber-400/60 bg-amber-500/20 px-2 py-0.5 font-medium text-amber-100">
                <Sparkles className="h-3 w-3 text-amber-300" />
                Verdict Flipped!
              </span>
            ) : null}
          </div>

          {onResetCounterfactuals ? (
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
      ) : null}

      {/* Final Verdict Headline (when complete) OR Live Deliberation Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          {ruling ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${verdictMeta.pillCls}`}
                >
                  {verdictMeta.consensusText}
                </span>
                <span className="font-mono text-xs text-zinc-400">
                  {Math.round(Number(ruling.avg_confidence ?? 0) * 100)}% avg
                  confidence
                </span>
                {typeof totalDurationMs === "number" ? (
                  <span className="inline-flex items-center gap-1 font-mono text-xs text-zinc-500">
                    · <Clock className="h-3 w-3" />
                    {(totalDurationMs / 1000).toFixed(1)}s
                  </span>
                ) : null}
              </div>

              <h2
                className={`mt-2 text-2xl font-semibold tracking-tight sm:text-3xl ${verdictMeta.headlineCls}`}
              >
                {verdictMeta.headline}
              </h2>
            </>
          ) : (
            <div>
              <span className="text-xs font-medium uppercase tracking-wider text-zinc-500">
                Live Verdict Balance
              </span>
              <h2 className="mt-1 text-xl font-medium text-white">
                {status === "streaming"
                  ? "Weighing verified evidence in real time..."
                  : "Awaiting courtroom evidence"}
              </h2>
            </div>
          )}
        </div>

        {/* Neat Credibility Scores with Plain-English Hover Tooltip */}
        <div
          title={CREDIBILITY_TOOLTIP}
          className="flex flex-wrap items-center gap-3 rounded-xl border border-white/[0.07] bg-[#060608] px-3.5 py-2 text-xs"
        >
          <span className="inline-flex items-center gap-1.5 text-zinc-300">
            <span className="h-2 w-2 rounded-full bg-red-500" />
            Prosecution Credibility:{" "}
            <strong className="font-mono text-white">{prosCred}%</strong>
          </span>
          <span className="text-zinc-700">|</span>
          <span className="inline-flex items-center gap-1.5 text-zinc-300">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            Defence Credibility:{" "}
            <strong className="font-mono text-white">{defCred}%</strong>
          </span>
          <Info className="h-3.5 w-3.5 text-zinc-500" />
        </div>
      </div>

      {/* Sleek Horizontal Verdict Meter Bar (REFUTED ←→ SUPPORTED) */}
      <div className="mt-5">
        <div className="flex items-center justify-between text-[11px] font-medium uppercase tracking-wider">
          <span className="text-red-400/90">← Refuted</span>
          <span className="inline-flex items-center gap-1.5 font-mono text-xs text-zinc-300">
            {clampedMeter.toFixed(1)} / 100
            {isReVoting ? (
              <Loader2 className="h-3 w-3 animate-spin text-amber-400" />
            ) : null}
          </span>
          <span className="text-emerald-400/90">Supported →</span>
        </div>

        <div className="relative mt-2 h-2.5 w-full rounded-full bg-white/[0.08]">
          <div
            className="h-full w-full rounded-full opacity-55"
            style={{
              background:
                "linear-gradient(90deg, rgba(239,68,68,0.65) 0%, rgba(255,255,255,0.06) 42%, rgba(255,255,255,0.06) 58%, rgba(16,185,129,0.65) 100%)",
            }}
          />

          {/* 50.0 Neutral center line */}
          <div
            className="pointer-events-none absolute -bottom-1 -top-1 w-px -translate-x-1/2 bg-white/25"
            style={{ left: "50%" }}
          />

          {/* Ghost Original Lock tick when simulating What-If */}
          {clampedOriginal !== null ? (
            <div
              className="pointer-events-none absolute -bottom-1.5 -top-1.5 -translate-x-1/2 transition-all duration-300"
              style={{ left: `${clampedOriginal}%` }}
              title={`Original Verdict Score: ${clampedOriginal.toFixed(1)}`}
            >
              <div className="h-5 w-1.5 rounded-sm border border-dashed border-white/60 bg-white/15" />
            </div>
          ) : null}

          {/* Active Meter Needle */}
          <div
            className="pointer-events-none absolute top-1/2 -translate-x-1/2 -translate-y-1/2 transition-all duration-500 ease-out"
            style={{ left: `${clampedMeter}%` }}
          >
            <div
              className={`h-4 w-2.5 rounded-full border ${
                reVoteResult
                  ? "border-amber-200 bg-amber-400 shadow-[0_0_14px_rgba(245,158,11,0.9)]"
                  : "border-white bg-white shadow-[0_0_12px_rgba(255,255,255,0.85)]"
              }`}
            />
          </div>
        </div>
      </div>

      {/* Compact 3-Chip Row of the 3 Blind Jurors */}
      {jurorVotes.length > 0 || ruling ? (
        <div className="mt-6 border-t border-white/[0.07] pt-5">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-medium text-zinc-400">
              Blind 3-Model Jury (voted only on verified quotes):
            </span>
            {onOpenAgentRoom ? (
              <button
                type="button"
                onClick={() => onOpenAgentRoom("jury")}
                className="inline-flex items-center gap-1 text-xs font-medium text-zinc-300 transition hover:text-white"
              >
                Inspect full reasoning in Agent Room
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
            {JURY_SEATS.map((seat) => {
              const vote = votesBySeat[seat.id];
              if (!vote) {
                const finishedWithoutVote =
                  status === "complete" ||
                  status === "error" ||
                  Boolean(ruling);
                const unpolledLabel =
                  jurorVotes.length === 0 &&
                  Number(ruling?.avg_confidence ?? 0) === 0
                    ? "Skipped — No Evidence"
                    : "Not Polled";

                return (
                  <div
                    key={seat.id}
                    className="flex items-center justify-between rounded-xl border border-dashed border-white/10 bg-[#060608]/50 px-3.5 py-2.5 text-xs text-zinc-500"
                  >
                    <span>{seat.defaultFamily}</span>
                    {finishedWithoutVote ? (
                      <span className="font-mono text-[11px] text-zinc-500">
                        {unpolledLabel}
                      </span>
                    ) : (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-zinc-400" />
                    )}
                  </div>
                );
              }

              const meta = chipVoteMeta(vote.verdict);
              const confPct = Math.round(Number(vote.confidence ?? 0) * 100);
              const isDissenter =
                ruling?.consensus === "SPLIT" &&
                ruling?.dissenting_vote?.juror_id === vote.juror_id;

              return (
                <div
                  key={seat.id}
                  title={vote.one_line_reasoning}
                  className={`flex items-center justify-between gap-2 rounded-xl border bg-[#060608] px-3.5 py-2.5 text-xs ${
                    isDissenter
                      ? "border-amber-500/40"
                      : "border-white/[0.07]"
                  }`}
                >
                  <span className="truncate font-medium text-zinc-200">
                    {vote.model_family || seat.defaultFamily}
                  </span>
                  <span
                    className={`inline-flex shrink-0 items-center gap-1.5 font-mono font-medium ${meta.textCls}`}
                  >
                    <span className={`h-1.5 w-1.5 rounded-full ${meta.dotCls}`} />
                    {vote.verdict} · {confPct}%
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Clean 1-Card Callout if SPLIT or HUNG JURY */}
      {ruling?.consensus === "SPLIT" && ruling?.dissenting_vote ? (
        <div
          role="note"
          className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/[0.05] p-4"
        >
          <div className="flex items-center gap-2 text-xs font-medium text-amber-200">
            <MessageSquareWarning className="h-4 w-4 text-amber-400" />
            Why one AI model disagreed ({ruling.dissenting_vote.model_family} voted{" "}
            {ruling.dissenting_vote.verdict}):
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-zinc-200">
            &ldquo;{ruling.dissenting_vote.one_line_reasoning}&rdquo;
          </p>
        </div>
      ) : null}

      {(ruling?.consensus === "HUNG_JURY" ||
        ruling?.final_verdict === "HUNG_JURY") &&
      ruling?.contradiction_summary ? (
        <div
          role="alert"
          className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/[0.05] p-4"
        >
          <div className="flex items-center gap-2 text-xs font-medium text-amber-200">
            <AlertOctagon className="h-4 w-4 text-amber-400" />
            Why the 3 AI models refused to guess:
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-zinc-200">
            {ruling.contradiction_summary}
          </p>
        </div>
      ) : null}
    </section>
  );
}
