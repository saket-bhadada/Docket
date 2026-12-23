import React from "react";
import {
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  HelpCircle,
  KeyRound,
  Loader2,
  MessageSquareWarning,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  XCircle,
} from "lucide-react";

const JURY_SEATS = [
  { id: "juror_1", label: "Seat 01", defaultFamily: "OpenAI GPT-OSS" },
  { id: "juror_2", label: "Seat 02", defaultFamily: "Alibaba Qwen" },
  { id: "juror_3", label: "Seat 03", defaultFamily: "Google Gemma" },
];

function verdictVisuals(verdict, consensus) {
  if (consensus === "HUNG_JURY" || verdict === "HUNG_JURY") {
    return {
      border: "border-amber-500/35",
      bg: "bg-white/[0.025]",
      pill: "border border-amber-500/35 bg-amber-500/10 text-amber-200",
      headline: "text-amber-300",
      bar: "bg-amber-400",
      Icon: HelpCircle,
    };
  }

  switch (verdict) {
    case "SUPPORTED":
      return {
        border: "border-emerald-500/35",
        bg: "bg-emerald-500/[0.04]",
        pill: "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
        headline: "text-emerald-300",
        bar: "bg-emerald-400",
        Icon: CheckCircle2,
      };
    case "REFUTED":
      return {
        border: "border-red-500/35",
        bg: "bg-red-500/[0.04]",
        pill: "border border-red-500/35 bg-red-500/10 text-red-300",
        headline: "text-red-300",
        bar: "bg-red-400",
        Icon: XCircle,
      };
    case "UNVERIFIABLE":
    default:
      return {
        border: "border-amber-500/35",
        bg: "bg-amber-500/[0.04]",
        pill: "border border-amber-500/35 bg-amber-500/10 text-amber-300",
        headline: "text-amber-300",
        bar: "bg-amber-400",
        Icon: HelpCircle,
      };
  }
}

function consensusBadgeMeta(consensus, finalVerdict) {
  if (consensus === "UNANIMOUS") {
    const cls =
      finalVerdict === "SUPPORTED"
        ? "border-emerald-500/35 bg-emerald-500/15 text-emerald-200"
        : "border-red-500/35 bg-red-500/15 text-red-200";
    return { text: "3–0 UNANIMOUS", cls };
  }
  if (consensus === "SPLIT") {
    return {
      text: "2–1 SPLIT VERDICT",
      cls: "border-amber-500/35 bg-amber-500/15 text-amber-200",
    };
  }
  if (consensus === "HUNG_JURY") {
    return {
      text: "HUNG JURY",
      cls: "border-amber-500/40 bg-amber-500/15 text-amber-200",
    };
  }
  return {
    text: consensus || "DELIBERATING",
    cls: "border-white/15 bg-white/[0.05] text-zinc-300",
  };
}

function formatVerdictLabel(v) {
  if (!v) return "PENDING";
  return v === "HUNG_JURY" ? "HUNG JURY" : String(v);
}

export default function JuryPanel({
  jurorVotes = [],
  ruling = null,
  originalRuling = null,
  reVoteResult = null,
  isReVoting = false,
  isStressTesting = false,
  stressTestResult = null,
  activePhase = "idle",
  totalDurationMs = null,
  exhibits = [],
  onHoverExhibit,
  onInspectExhibit,
  onRunStressTest,
  onResetCounterfactuals,
}) {
  const showPanel =
    activePhase === "deliberation" ||
    jurorVotes.length > 0 ||
    Boolean(ruling);

  if (!showPanel) return null;

  const votesBySeat = Object.fromEntries(
    jurorVotes.map((v) => [v.juror_id, v])
  );
  const exhibitsById = Object.fromEntries(
    exhibits.map((e) => [e.exhibit_id, e])
  );

  const handleSelectExhibitId = (eid) => {
    const found = exhibitsById[eid];
    if (found && onInspectExhibit) {
      onInspectExhibit(found);
    }
  };

  const headerVisuals = verdictVisuals(ruling?.final_verdict, ruling?.consensus);
  const HeaderIcon = headerVisuals.Icon;
  const consensusBadge = consensusBadgeMeta(
    ruling?.consensus,
    ruling?.final_verdict
  );

  const originalVerdictText = formatVerdictLabel(
    reVoteResult?.original_verdict || originalRuling?.final_verdict
  );
  const simulatedVerdictText = formatVerdictLabel(ruling?.final_verdict);

  const isFragile =
    stressTestResult?.classification &&
    stressTestResult.classification.toUpperCase().startsWith("FRAGILE");

  return (
    <section
      aria-label="Blind 3-Model Jury Deliberation and Fragility Stress Test"
      className="vesper-glass space-y-5 rounded-2xl p-5 shadow-glass-card sm:p-6"
    >
      {/* Section Header */}
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-white/[0.08] pb-3.5">
        <h2 className="text-lg font-medium tracking-tight text-white">
          Blind{" "}
          <span className="font-serif text-xl italic font-normal text-zinc-300">
            3-Model
          </span>{" "}
          Jury
        </h2>
        <span className="font-mono text-[11px] text-zinc-500">
          Struck exhibits sealed from jurors · 3 independent model families
        </span>
      </div>

      {/* 1. Verdict Header Card */}
      {ruling ? (
        <div
          className={`rounded-2xl border p-5 ${headerVisuals.border} ${headerVisuals.bg}`}
        >
          {/* Counterfactual Re-Vote Comparison Banner */}
          {reVoteResult ? (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-[#08080b]/90 px-3.5 py-2.5">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="rounded border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-amber-200">
                  COUNTERFACTUAL RE-VOTE
                </span>
                <span className="font-mono text-xs text-zinc-400">
                  Original:{" "}
                  <strong className="text-white">{originalVerdictText}</strong>
                </span>
                <ArrowRight className="h-3.5 w-3.5 text-zinc-500" />
                <span className="font-mono text-xs text-zinc-400">
                  Simulated:{" "}
                  <strong className="text-amber-300">
                    {simulatedVerdictText}
                  </strong>
                </span>
                {reVoteResult.verdict_flipped ? (
                  <span className="inline-flex items-center gap-1 rounded border border-amber-400/60 bg-amber-500/20 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-amber-100">
                    <Sparkles className="h-3 w-3 text-amber-300" />
                    VERDICT FLIPPED
                  </span>
                ) : (
                  <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] uppercase text-zinc-400">
                    Verdict Held
                  </span>
                )}
              </div>

              {onResetCounterfactuals ? (
                <button
                  type="button"
                  disabled={isReVoting}
                  onClick={onResetCounterfactuals}
                  className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 font-mono text-[10px] font-medium uppercase text-[#050507] transition hover:bg-zinc-200 disabled:opacity-50"
                >
                  <RotateCcw className="h-3 w-3" />
                  Restore Original
                </button>
              ) : null}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-start gap-3.5">
              <div className="rounded-xl border border-white/10 bg-white/[0.04] p-2.5">
                <HeaderIcon className={`h-6 w-6 ${headerVisuals.headline}`} />
              </div>

              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-md border px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider ${consensusBadge.cls}`}
                  >
                    {consensusBadge.text}
                  </span>

                  <span className="font-mono text-xs text-zinc-400">
                    Confidence{" "}
                    <strong className="text-white">
                      {(Number(ruling.avg_confidence ?? 0) * 100).toFixed(0)}%
                    </strong>
                  </span>

                  <span className="font-mono text-xs text-zinc-500">
                    · Meter{" "}
                    <strong className="text-zinc-200">
                      {Number(ruling.final_meter_score ?? 50).toFixed(1)}
                    </strong>
                  </span>

                  {typeof totalDurationMs === "number" ? (
                    <span className="inline-flex items-center gap-1 font-mono text-xs text-zinc-500">
                      · <Clock className="h-3 w-3" />
                      {(totalDurationMs / 1000).toFixed(1)}s
                    </span>
                  ) : null}
                </div>

                <h3
                  className={`mt-2 text-2xl font-medium tracking-tight sm:text-3xl ${headerVisuals.headline}`}
                >
                  Verdict:{" "}
                  <span className="font-serif italic font-normal">
                    {formatVerdictLabel(ruling.final_verdict)}
                  </span>
                </h3>
              </div>
            </div>

            {isReVoting ? (
              <span className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/[0.04] px-3 py-1.5 font-mono text-xs text-zinc-200">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-white" />
                Updating deliberation...
              </span>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between rounded-2xl border border-white/10 bg-white/[0.03] px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <Loader2 className="h-4 w-4 animate-spin text-white" />
            <span className="text-sm text-zinc-200">
              Blind 3-model jury deliberating on surviving admitted exhibits...
            </span>
          </div>
          <span className="font-mono text-xs text-zinc-400">
            {jurorVotes.length} / 3 Votes
          </span>
        </div>
      )}

      {/* 2. Conditional Anti-False-Confidence Callouts */}
      {ruling?.consensus === "SPLIT" && ruling?.dissenting_vote ? (
        <div
          role="note"
          className="rounded-2xl border border-amber-500/35 bg-amber-500/[0.05] p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium uppercase tracking-wider text-amber-300">
              <MessageSquareWarning className="h-4 w-4 text-amber-400" />
              Dissenting Opinion · {ruling.dissenting_vote.model_family}
            </span>

            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] text-zinc-500">
                {ruling.dissenting_vote.model_id}
              </span>
              <span
                className={`rounded px-2 py-0.5 font-mono text-[10px] font-medium uppercase ${
                  verdictVisuals(ruling.dissenting_vote.verdict).pill
                }`}
              >
                {ruling.dissenting_vote.verdict} (
                {(
                  Number(ruling.dissenting_vote.confidence ?? 0) * 100
                ).toFixed(0)}
                %)
              </span>
            </div>
          </div>

          <p className="mt-2 text-xs leading-relaxed text-zinc-200">
            &ldquo;{ruling.dissenting_vote.one_line_reasoning}&rdquo;
          </p>
        </div>
      ) : null}

      {ruling?.consensus === "HUNG_JURY" && ruling?.contradiction_summary ? (
        <div
          role="alert"
          className="rounded-2xl border border-amber-500/35 bg-amber-500/[0.05] p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium uppercase tracking-wider text-amber-200">
              <AlertOctagon className="h-4 w-4 text-amber-400" />
              Hung Jury — Unresolved Factual Contradiction
            </span>
            <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] uppercase text-zinc-300">
              Anti-False-Confidence Safeguard
            </span>
          </div>

          <p className="mt-2 text-xs leading-relaxed text-zinc-200">
            {ruling.contradiction_summary}
          </p>
          <p className="mt-1.5 text-[11px] text-zinc-500">
            PERJURY abstains from outputting false confidence whenever
            cross-family jurors deadlock or average below 60% confidence.
          </p>
        </div>
      ) : null}

      {/* 3. Three Independent Blind Juror Cards */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
        {JURY_SEATS.map((seat) => {
          const vote = votesBySeat[seat.id];
          if (!vote) {
            const isFinished =
              activePhase === "complete" || Boolean(ruling);
            const skipText =
              jurorVotes.length === 0 &&
              Number(ruling?.avg_confidence ?? 0) === 0
                ? "Skipped — No Evidence"
                : "Not Polled";

            return (
              <div
                key={seat.id}
                className="flex min-h-[168px] flex-col justify-between rounded-2xl border border-dashed border-white/10 bg-white/[0.015] p-4"
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                    {seat.label}
                  </span>
                  <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                    {seat.defaultFamily}
                  </span>
                </div>

                {isFinished ? (
                  <p className="my-4 text-xs text-zinc-500">
                    Juror deliberation bypassed because no verified exhibits
                    survived onto the record.
                  </p>
                ) : (
                  <div className="my-4 space-y-2">
                    <div className="h-2 w-3/4 animate-pulse rounded bg-white/10" />
                    <div className="h-2 w-1/2 animate-pulse rounded bg-white/10" />
                  </div>
                )}

                <div className="flex items-center gap-2 text-xs text-zinc-500">
                  {isFinished ? (
                    <span className="font-mono text-[10px] uppercase text-zinc-500">
                      {skipText}
                    </span>
                  ) : (
                    <>
                      <Loader2 className="h-3 w-3 animate-spin text-white" />
                      <span className="font-mono text-[10px] uppercase">
                        Reviewing record...
                      </span>
                    </>
                  )}
                </div>
              </div>
            );
          }

          const vStyle = verdictVisuals(vote.verdict);
          const VoteIcon = vStyle.Icon;
          const confPct = Math.max(
            0,
            Math.min(100, Math.round(Number(vote.confidence ?? 0) * 100))
          );
          const isDissenter =
            ruling?.consensus === "SPLIT" &&
            ruling?.dissenting_vote?.juror_id === vote.juror_id;

          return (
            <article
              key={vote.juror_id}
              className={`flex flex-col justify-between rounded-2xl border p-4 transition ${
                isDissenter
                  ? "border-amber-500/40 bg-amber-500/[0.04]"
                  : "border-white/[0.08] bg-[#0a0a0e]/85 hover:border-white/[0.18]"
              }`}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[10px] uppercase tracking-widest text-zinc-500">
                        {seat.label}
                      </span>
                      <span className="rounded border border-white/10 bg-white/[0.05] px-2 py-0.5 font-mono text-[10px] text-zinc-200">
                        {vote.model_family}
                      </span>
                      {vote.used_fallback === true ? (
                        <span
                          title="Primary provider rate-limited; routed to fallback model"
                          className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[9px] uppercase text-amber-300"
                        >
                          Fallback
                        </span>
                      ) : null}
                    </div>

                    <div
                      className="mt-1 truncate font-mono text-[11px] text-zinc-500"
                      title={vote.model_id}
                    >
                      {vote.model_id}
                    </div>
                  </div>

                  <span
                    className={`inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[10px] font-medium uppercase ${vStyle.pill}`}
                  >
                    <VoteIcon className="h-3 w-3" />
                    {vote.verdict}
                  </span>
                </div>

                {/* Thin Precision Confidence Bar */}
                <div className="mt-3">
                  <div className="flex items-center justify-between font-mono text-[10px] text-zinc-500">
                    <span>Confidence</span>
                    <strong className="text-zinc-200">{confPct}%</strong>
                  </div>
                  <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${vStyle.bar}`}
                      style={{ width: `${confPct}%` }}
                    />
                  </div>
                </div>

                <p className="mt-3 text-xs leading-relaxed text-zinc-300">
                  &ldquo;{vote.one_line_reasoning}&rdquo;
                </p>
              </div>

              <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.07] pt-2.5">
                <span className="font-mono text-[10px] uppercase text-zinc-600">
                  Decisive
                </span>

                {Array.isArray(vote.decisive_exhibit_ids) &&
                vote.decisive_exhibit_ids.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1">
                    {vote.decisive_exhibit_ids.map((eid) => (
                      <button
                        key={eid}
                        type="button"
                        onClick={() => handleSelectExhibitId(eid)}
                        onMouseEnter={() => onHoverExhibit?.(eid)}
                        onMouseLeave={() => onHoverExhibit?.(null)}
                        className="rounded border border-white/10 bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-zinc-200 transition hover:border-white/30 hover:bg-white/10 hover:text-white"
                        title={`Inspect exhibit ${eid}`}
                      >
                        {eid}
                      </button>
                    ))}
                  </div>
                ) : (
                  <span className="font-mono text-[10px] text-zinc-600">
                    None
                  </span>
                )}
              </div>
            </article>
          );
        })}
      </div>

      {/* 4. Automated Fragility Stress Test Bar */}
      {ruling ? (
        <div className="rounded-2xl border border-white/[0.08] bg-[#0a0a0e]/85 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-medium text-white">
                Automated{" "}
                <span className="font-serif text-base italic font-normal text-zinc-300">
                  Fragility
                </span>{" "}
                Stress Test
              </h3>
              <p className="mt-0.5 text-xs text-zinc-500">
                Runs parallel leave-one-out removals &amp; perjury
                reinstatements across the blind 3-model jury.
              </p>
            </div>

            <button
              type="button"
              onClick={onRunStressTest}
              disabled={isStressTesting || isReVoting}
              className="inline-flex items-center gap-2 rounded-[10px] bg-white px-4 py-2 text-xs font-medium text-[#050507] transition hover:bg-zinc-200 disabled:cursor-not-allowed disabled:bg-white/15 disabled:text-zinc-500"
            >
              {isStressTesting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Running parallel leave-one-out jury re-votes...
                </>
              ) : stressTestResult ? (
                "Re-Run Fragility Stress Test"
              ) : (
                "Run Fragility Stress Test"
              )}
            </button>
          </div>

          {stressTestResult ? (
            <div className="mt-4 space-y-3.5 border-t border-white/[0.08] pt-4">
              <div
                className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 ${
                  isFragile
                    ? "border-amber-500/40 bg-amber-500/[0.06]"
                    : "border-emerald-500/35 bg-emerald-500/[0.05]"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  {isFragile ? (
                    <ShieldAlert className="h-5 w-5 shrink-0 text-amber-400" />
                  ) : (
                    <ShieldCheck className="h-5 w-5 shrink-0 text-emerald-400" />
                  )}
                  <div>
                    <span
                      className={`font-mono text-xs font-semibold uppercase tracking-wider ${
                        isFragile ? "text-amber-200" : "text-emerald-300"
                      }`}
                    >
                      {stressTestResult.classification}
                    </span>
                    <p className="text-[11px] text-zinc-400">
                      {isFragile
                        ? `Keystone single point of failure identified on ${stressTestResult.keystone_exhibit_ids.join(
                            ", "
                          )}.`
                        : "Ruling withstood all leave-one-out exhibit removals."}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 font-mono text-[10px]">
                  <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-1 text-zinc-300">
                    {stressTestResult.results?.length || 0} Tested
                  </span>
                  {stressTestResult.verdict_saving_objection_ids?.length > 0 ? (
                    <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-1 text-emerald-200">
                      {stressTestResult.verdict_saving_objection_ids.length}{" "}
                      Verdict-Saving Objection(s)
                    </span>
                  ) : null}
                </div>
              </div>

              {Array.isArray(stressTestResult.results) &&
              stressTestResult.results.length > 0 ? (
                <div className="overflow-x-auto rounded-xl border border-white/[0.08]">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-white/[0.08] bg-white/[0.025] font-mono text-[10px] uppercase text-zinc-500">
                      <tr>
                        <th className="px-3 py-2.5">Exhibit</th>
                        <th className="px-3 py-2.5">Perturbation</th>
                        <th className="px-3 py-2.5">Simulated Verdict</th>
                        <th className="px-3 py-2.5">Meter</th>
                        <th className="px-3 py-2.5">Outcome</th>
                        <th className="px-3 py-2.5">Badge</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.06]">
                      {stressTestResult.results.map((row) => (
                        <tr
                          key={`${row.exhibit_id}-${row.action}`}
                          className="transition hover:bg-white/[0.03]"
                        >
                          <td className="px-3 py-2.5">
                            <button
                              type="button"
                              onClick={() =>
                                handleSelectExhibitId(row.exhibit_id)
                              }
                              onMouseEnter={() =>
                                onHoverExhibit?.(row.exhibit_id)
                              }
                              onMouseLeave={() => onHoverExhibit?.(null)}
                              className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[11px] text-white hover:border-white/30"
                            >
                              {row.exhibit_id}
                            </button>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[11px] text-zinc-400">
                            {row.action === "reinstated"
                              ? "Lie Reinstated"
                              : "Pulled"}
                          </td>
                          <td className="px-3 py-2.5">
                            <span
                              className={`rounded px-2 py-0.5 font-mono text-[10px] uppercase ${
                                verdictVisuals(row.new_verdict).pill
                              }`}
                            >
                              {formatVerdictLabel(row.new_verdict)}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[11px] text-zinc-300">
                            {Number(row.new_meter_score ?? 50).toFixed(1)}
                          </td>
                          <td className="px-3 py-2.5 font-mono text-[10px]">
                            {row.verdict_flipped ? (
                              <span className="inline-flex items-center gap-1 font-medium uppercase text-amber-300">
                                <AlertTriangle className="h-3 w-3" />
                                Flipped
                              </span>
                            ) : (
                              <span className="uppercase text-zinc-600">
                                Held
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2.5">
                            {row.badge === "KEYSTONE_EVIDENCE" ? (
                              <span className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] uppercase text-amber-200">
                                <KeyRound className="h-3 w-3" />
                                KEYSTONE
                              </span>
                            ) : row.badge === "VERDICT_SAVING_OBJECTION" ? (
                              <span className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] uppercase text-emerald-200">
                                <ShieldCheck className="h-3 w-3" />
                                VERDICT-SAVING
                              </span>
                            ) : (
                              <span className="font-mono text-[10px] text-zinc-700">
                                —
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
