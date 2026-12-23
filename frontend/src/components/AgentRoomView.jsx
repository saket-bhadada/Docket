import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowUpRight,
  CheckCircle2,
  HelpCircle,
  Loader2,
  ScanSearch,
  Sparkles,
  XCircle,
} from "lucide-react";
import AgentAvatar from "./AgentAvatar.jsx";
import { AGENT_FILTERS, buildAgentTranscript } from "../utils/agentTranscript.js";
import {
  formatSourceStatusPlain,
  getPlainBailiffMeta,
} from "../utils/plainLabels.js";

const EMPTY_ROLE_GUIDE = [
  {
    role: "discovery",
    name: "Discovery Agent",
    desc: "Fetches live web articles (and any links cited inside an AI answer) so everyone debates real text.",
  },
  {
    role: "prosecution",
    name: "Prosecution AI",
    desc: "Argues the claim or chatbot answer is false or misleading using verbatim quotes from the sources.",
  },
  {
    role: "defence",
    name: "Defence AI",
    desc: "Argues the claim or chatbot answer is accurate and supported using verbatim quotes from the sources.",
  },
  {
    role: "bailiff",
    name: "Bailiff Checker",
    desc: "Deterministic RapidFuzz code + ±500-char context scanner that strikes fake or cropped quotes before jurors see them.",
  },
  {
    role: "jury",
    name: "3-Model Blind Jury",
    desc: "OpenAI GPT-OSS, Alibaba Qwen, and Google Gemma vote independently on surviving verified quotes only.",
  },
];

function voteBadgeStyle(verdict) {
  if (verdict === "SUPPORTED") {
    return {
      cls: "border border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
      Icon: CheckCircle2,
    };
  }
  if (verdict === "REFUTED") {
    return {
      cls: "border border-red-500/35 bg-red-500/10 text-red-300",
      Icon: XCircle,
    };
  }
  return {
    cls: "border border-amber-500/35 bg-amber-500/10 text-amber-200",
    Icon: HelpCircle,
  };
}

export default function AgentRoomView({
  trialState,
  initialFilter = "all",
  filterSyncKey = 0,
  onInspectExhibit,
  onRunInstantDemo,
  onJumpToEvidence,
}) {
  const [selectedAgent, setSelectedAgent] = useState(initialFilter || "all");

  useEffect(() => {
    setSelectedAgent(initialFilter || "all");
  }, [initialFilter, filterSyncKey]);

  const { entries, counts } = useMemo(
    () => buildAgentTranscript(trialState),
    [trialState]
  );

  const exhibitsById = useMemo(
    () =>
      Object.fromEntries(
        (trialState?.exhibits || []).map((ex) => [ex.exhibit_id, ex])
      ),
    [trialState?.exhibits]
  );

  const visibleEntries =
    selectedAgent === "all"
      ? entries
      : entries.filter((item) => item.agent === selectedAgent);

  const isIdleEmpty =
    trialState?.status === "idle" && entries.length === 0;
  const isStreaming = trialState?.status === "streaming";

  return (
    <section
      aria-label="Agent Room Transcript and Inspector"
      className="mx-auto max-w-5xl space-y-6"
    >
      {/* Header Card */}
      <div className="rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-medium tracking-tight text-white sm:text-3xl">
              Agent{" "}
              <span className="font-serif italic font-normal text-zinc-300">
                Transcript
              </span>{" "}
              Room
            </h1>
            <p className="mt-1 text-sm text-zinc-400">
              Every source fetched, every word argued by both AI lawyers, every
              Bailiff fact-check, and every blind juror vote — step by step.
            </p>
          </div>

          {trialState?.inputText ? (
            <button
              type="button"
              onClick={onJumpToEvidence}
              className="rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/25 hover:text-white"
            >
              ← Back to Verdict &amp; Evidence
            </button>
          ) : null}
        </div>

        {trialState?.inputText ? (
          <div className="mt-4 rounded-xl border border-white/[0.07] bg-[#060608] px-4 py-3">
            <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
              {trialState.mode === "chatbot_audit"
                ? "Audited AI Answer"
                : "Claim Under Trial"}
            </span>
            <p className="mt-1 text-sm leading-relaxed text-zinc-200">
              {trialState.inputText}
            </p>
          </div>
        ) : null}

        {/* 1. Top Agent Filter Pills */}
        <div
          role="tablist"
          aria-label="Filter Transcript by AI Agent"
          className="mt-5 flex flex-wrap gap-2"
        >
          {AGENT_FILTERS.map((f) => {
            const active = selectedAgent === f.id;
            const count = counts[f.id] ?? 0;
            return (
              <button
                key={f.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setSelectedAgent(f.id)}
                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-left text-xs transition ${
                  active
                    ? "border-white/30 bg-white text-[#060608] font-medium"
                    : "border-white/[0.08] bg-[#060608]/80 text-zinc-300 hover:border-white/20 hover:text-white"
                }`}
              >
                {f.id !== "all" ? (
                  <AgentAvatar role={f.avatarRole} size="xs" />
                ) : null}
                <span>{f.label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
                    active
                      ? "bg-[#060608]/15 text-[#060608]"
                      : "bg-white/[0.06] text-zinc-400"
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 4. Empty State before running a trial */}
      {isIdleEmpty ? (
        <div className="rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6 sm:p-8">
          <div className="max-w-xl">
            <h2 className="text-lg font-medium text-white">
              Meet the 5 Agents in the Room
            </h2>
            <p className="mt-1 text-sm text-zinc-400">
              Start a trial or replay an instant case to watch each agent speak
              and check one another in real time.
            </p>
          </div>

          <div className="mt-6 divide-y divide-white/[0.06] rounded-xl border border-white/[0.07] bg-[#060608]">
            {EMPTY_ROLE_GUIDE.map((item) => (
              <div
                key={item.role}
                className="flex items-start gap-3.5 px-4 py-3.5"
              >
                <AgentAvatar role={item.role} size="md" className="mt-0.5" />
                <div className="min-w-0">
                  <div className="text-sm font-medium text-white">
                    {item.name}
                  </div>
                  <p className="mt-0.5 text-xs leading-relaxed text-zinc-400">
                    {item.desc}
                  </p>
                </div>
              </div>
            ))}
          </div>

          <div className="mt-6">
            <button
              type="button"
              onClick={onRunInstantDemo}
              className="inline-flex items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-medium text-[#060608] transition hover:bg-zinc-200"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Run an Instant Case to Watch Agents Live
            </button>
          </div>
        </div>
      ) : (
        /* 2. Chronological Conversation / Transcript Feed */
        <div className="space-y-4">
          {visibleEntries.length === 0 && !isStreaming ? (
            <div className="rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-8 text-center text-sm text-zinc-400">
              No messages from this agent yet.
            </div>
          ) : null}

          {visibleEntries.map((entry) => {
            // --- A. Discovery Agent Card ---
            if (entry.agent === "discovery") {
              return (
                <article
                  key={entry.id}
                  className="animate-exhibit-enter rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-4">
                    <div className="flex items-center gap-3">
                      <AgentAvatar role="discovery" size="md" />
                      <div>
                        <div className="text-sm font-medium text-white">
                          {entry.agentName}
                        </div>
                        <div className="text-xs text-zinc-500">
                          {entry.roleSubtitle}
                        </div>
                      </div>
                    </div>
                    <span className="rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-zinc-400">
                      {entry.stageTag}
                    </span>
                  </div>

                  <p className="mt-4 text-xs text-zinc-400">
                    Fetched{" "}
                    <strong className="text-white">
                      {entry.sources.length} web sources
                    </strong>
                    {entry.totalChars > 0
                      ? ` (${(entry.totalChars / 1000).toFixed(
                          1
                        )}k characters of primary text)`
                      : ""}
                    :
                  </p>

                  <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    {entry.sources.map((src) => {
                      const statusMeta = formatSourceStatusPlain(
                        src.fetch_status
                      );
                      const isOwnCitation = src.origin === "chatbot_citation";
                      return (
                        <a
                          key={src.source_id}
                          href={src.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="group flex items-start justify-between gap-3 rounded-xl border border-white/[0.07] bg-[#060608] p-3.5 transition hover:border-white/25"
                        >
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-mono text-xs font-medium text-white">
                                {src.source_id}
                              </span>
                              <span
                                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${statusMeta.cls}`}
                              >
                                {statusMeta.label}
                              </span>
                              {isOwnCitation ? (
                                <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                                  Chatbot’s Own Citation
                                </span>
                              ) : null}
                            </div>
                            <div className="mt-1 truncate text-xs font-medium text-zinc-200 group-hover:text-white">
                              {src.title || src.domain}
                            </div>
                            <div className="mt-0.5 truncate font-mono text-[11px] text-zinc-500">
                              {src.domain || src.url}
                            </div>
                          </div>
                          <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500 transition group-hover:text-white" />
                        </a>
                      );
                    })}
                  </div>
                </article>
              );
            }

            // --- B. Prosecution / Defence Lawyer Card ---
            if (entry.agent === "prosecution" || entry.agent === "defence") {
              const isPros = entry.agent === "prosecution";
              return (
                <article
                  key={entry.id}
                  className="animate-exhibit-enter rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-4">
                    <div className="flex items-center gap-3">
                      <AgentAvatar role={entry.avatarRole} size="md" />
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium text-white">
                            {entry.agentName}
                          </span>
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              isPros ? "bg-red-500" : "bg-emerald-500"
                            }`}
                          />
                        </div>
                        <div className="text-xs text-zinc-500">
                          {entry.roleSubtitle}
                        </div>
                      </div>
                    </div>
                    <span className="rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] text-zinc-300">
                      {entry.stageTag}
                    </span>
                  </div>

                  {entry.thesis ? (
                    <div className="mt-4">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                        Main Argument
                      </div>
                      <p className="mt-1.5 text-sm leading-relaxed text-white">
                        {entry.thesis}
                      </p>
                    </div>
                  ) : null}

                  {entry.exhibits.length > 0 ? (
                    <div className="mt-4 space-y-3">
                      <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                        Submitted Evidence Quotes ({entry.exhibits.length})
                      </div>
                      {entry.exhibits.map((ex) => (
                        <div
                          key={ex.exhibit_id}
                          className="rounded-xl border border-white/[0.07] bg-[#060608] p-4"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-xs font-medium text-white">
                                {ex.exhibit_id}
                              </span>
                              <span className="rounded border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                                Cited {ex.source_id}
                              </span>
                            </div>
                            {ex.source_url ? (
                              <a
                                href={ex.source_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-500 hover:text-white"
                              >
                                {ex.source_title || ex.source_id}
                                <ArrowUpRight className="h-3 w-3" />
                              </a>
                            ) : null}
                          </div>

                          <p className="mt-2 text-xs leading-relaxed text-zinc-200">
                            {ex.argument}
                          </p>

                          <blockquote className="mt-2.5 border-l-2 border-white/20 pl-3 font-mono text-xs leading-relaxed text-zinc-300">
                            &ldquo;{ex.quote}&rdquo;
                          </blockquote>
                        </div>
                      ))}
                    </div>
                  ) : isStreaming ? (
                    <div className="mt-4 inline-flex items-center gap-2 text-xs text-zinc-500">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Sending submitted quotes to Bailiff Checker...
                    </div>
                  ) : null}
                </article>
              );
            }

            // --- C. Bailiff Checker Reply Card ---
            if (entry.agent === "bailiff") {
              const ex = entry.exhibit;
              const tier = ex.bailiff?.tier || "ADMITTED";
              const fuzzy = Number(ex.bailiff?.fuzzy_match_score ?? 0);
              const meta = getPlainBailiffMeta(tier, fuzzy);
              const omittedSentence =
                ex.bailiff?.context_diff?.omitted_sentence || null;

              return (
                <article
                  key={entry.id}
                  className={`animate-exhibit-enter rounded-2xl border bg-[#0d0e12] p-5 sm:ml-8 ${meta.cardBorderCls}`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <AgentAvatar role="bailiff" size="sm" />
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-medium text-white">
                            {entry.agentName}
                          </span>
                          <span className="font-mono text-xs text-zinc-400">
                            → Reply on{" "}
                            <strong className="text-white">
                              {ex.exhibit_id}
                            </strong>{" "}
                            ({entry.targetSide})
                          </span>
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {tier !== "INADMISSIBLE_UNREACHABLE" ? (
                        <span className="font-mono text-[11px] text-zinc-400">
                          {fuzzy.toFixed(1)}% match against {ex.source_id}
                        </span>
                      ) : null}
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium ${meta.pillCls}`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${meta.dotCls}`}
                        />
                        {meta.agentDecision}
                      </span>
                    </div>
                  </div>

                  {ex.bailiff?.rationale ? (
                    <p className="mt-3 text-xs leading-relaxed text-zinc-300">
                      {ex.bailiff.rationale}
                    </p>
                  ) : null}

                  {omittedSentence ? (
                    <div className="mt-3 rounded-xl border border-red-500/30 bg-red-950/20 p-3.5">
                      <div className="text-[11px] font-medium text-red-300">
                        Cropped Sentence Found in Source (±500 chars):
                      </div>
                      <p className="mt-1 font-mono text-xs leading-relaxed text-red-100">
                        &ldquo;{omittedSentence}&rdquo;
                      </p>
                    </div>
                  ) : null}

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                    <span className="font-mono text-[11px] text-zinc-500">
                      Quote checked: &ldquo;
                      {ex.quote.length > 78
                        ? `${ex.quote.slice(0, 78)}…`
                        : ex.quote}
                      &rdquo;
                    </span>

                    <button
                      type="button"
                      onClick={() => onInspectExhibit?.(ex)}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                        meta.isContextCut
                          ? "border border-red-500/40 bg-red-500/15 text-red-100 hover:bg-red-500/25"
                          : "border border-white/10 bg-white/[0.04] text-zinc-300 hover:border-white/25 hover:text-white"
                      }`}
                    >
                      <ScanSearch className="h-3.5 w-3.5" />
                      {meta.isContextCut
                        ? "Open Full ±500-Char Diff"
                        : "Inspect Quote Check"}
                    </button>
                  </div>
                </article>
              );
            }

            // --- D. Blind 3-Model Jury Card ---
            if (entry.agent === "jury" && entry.vote) {
              const vote = entry.vote;
              const vStyle = voteBadgeStyle(vote.verdict);
              const VoteIcon = vStyle.Icon;
              const confPct = Math.round(Number(vote.confidence || 0) * 100);

              return (
                <article
                  key={entry.id}
                  className={`animate-exhibit-enter rounded-2xl border bg-[#0d0e12] p-6 ${
                    entry.isDissenter
                      ? "border-amber-500/40"
                      : "border-white/[0.08]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] pb-4">
                    <div className="flex items-center gap-3">
                      <AgentAvatar role="jury" size="md" />
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-medium text-white">
                            {entry.agentName}
                          </span>
                          {entry.isDissenter ? (
                            <span className="rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-200">
                              Dissenting Opinion
                            </span>
                          ) : null}
                        </div>
                        <div className="font-mono text-[11px] text-zinc-500">
                          {vote.model_id}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-mono text-xs font-medium ${vStyle.cls}`}
                      >
                        <VoteIcon className="h-3.5 w-3.5" />
                        {vote.verdict} · {confPct}%
                      </span>
                    </div>
                  </div>

                  <p className="mt-4 text-sm leading-relaxed text-zinc-200">
                    &ldquo;{vote.one_line_reasoning}&rdquo;
                  </p>

                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <span className="text-xs text-zinc-500">
                      Decisive verified exhibits:
                    </span>
                    {Array.isArray(vote.decisive_exhibit_ids) &&
                    vote.decisive_exhibit_ids.length > 0 ? (
                      vote.decisive_exhibit_ids.map((eid) => (
                        <button
                          key={eid}
                          type="button"
                          onClick={() => {
                            const found = exhibitsById[eid];
                            if (found) onInspectExhibit?.(found);
                          }}
                          className="rounded-lg border border-white/12 bg-[#060608] px-2.5 py-1 font-mono text-xs text-zinc-200 transition hover:border-white/30 hover:text-white"
                        >
                          {eid}
                        </button>
                      ))
                    ) : (
                      <span className="font-mono text-xs text-zinc-500">
                        None cited
                      </span>
                    )}
                  </div>
                </article>
              );
            }

            return null;
          })}

          {/* 3. Live Auto-Stream Indicator */}
          {isStreaming ? (
            <div className="flex items-center justify-center gap-2.5 rounded-2xl border border-dashed border-white/12 bg-[#0d0e12]/70 p-4 text-xs text-zinc-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-white" />
              <span className="animate-pulse">Waiting for next agent...</span>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
