import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  FileSearch,
  HelpCircle,
  Loader2,
  Plus,
  Square,
} from "lucide-react";
import { fetchCachedCases } from "../api/client.js";
import AgentAvatar from "./AgentAvatar.jsx";
import {
  PLAIN_PROGRESS_STEPS,
  formatInstantCaseLabel,
  getPlainProgressState,
} from "../utils/plainLabels.js";

const MODE_OPTIONS = [
  {
    id: "claim",
    label: "Check a Claim",
    hint: "Paste a viral headline or statement",
    placeholder:
      "e.g., The Earth is flat — or — Drinking 4 cups of coffee reduces mortality by 30%",
    Icon: FileSearch,
  },
  {
    id: "chatbot_audit",
    label: "Audit an AI Answer",
    hint: "Paste a ChatGPT / Perplexity response with links",
    placeholder:
      "Paste a ChatGPT, Claude, or Perplexity answer (including any https:// links) to verify every claim and citation...",
    Icon: Bot,
  },
];

const HOW_IT_WORKS_STEPS = [
  "1. Two AI lawyers argue both sides using live web sources.",
  "2. Deterministic code catches fake or cropped quotes live.",
  "3. Three different AI models vote blind on what survives.",
];

export default function CaseInputBar({
  trialStatus = "idle",
  trialState = {},
  activeClaimText = "",
  composerInputRef = null,
  mode,
  onModeChange,
  inputText,
  onInputTextChange,
  isStreaming,
  activePhase,
  activeCachedCaseId,
  backendOnline,
  wakingBackend = false,
  casesRefreshKey = 0,
  onStartTrial,
  onCancelTrial,
  onNewTrial,
  onOpenAgentRoom,
}) {
  const [cachedCases, setCachedCases] = useState([]);
  const [casesLoading, setCasesLoading] = useState(true);
  const [howOpen, setHowOpen] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setCasesLoading(true);
    fetchCachedCases()
      .then((list) => {
        if (!cancelled) {
          setCachedCases(list);
          setCasesLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setCasesLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [backendOnline, casesRefreshKey]);

  const trimmedLen = String(inputText || "").trim().length;
  const canSubmit = trimmedLen >= 8 && trimmedLen <= 6000 && !isStreaming;
  const activeModeMeta =
    MODE_OPTIONS.find((m) => m.id === mode) || MODE_OPTIONS[0];

  const handleSubmit = (e) => {
    e.preventDefault();
    if (isStreaming) {
      onCancelTrial();
      return;
    }
    if (!canSubmit) return;
    onStartTrial({ mode, inputText, cachedCaseId: null });
  };

  const handleKeyDown = (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && canSubmit) {
      e.preventDefault();
      onStartTrial({ mode, inputText, cachedCaseId: null });
    }
  };

  const handleInstantCaseClick = (item) => {
    onModeChange(item.mode);
    onInputTextChange(item.input_text);
    onStartTrial({
      mode: item.mode,
      inputText: item.input_text,
      cachedCaseId: item.case_id,
    });
  };

  // -------------------------------------------------------------------------
  // ACTIVE TRIAL / COMPLETED SUMMARY HEADER + PLAIN-ENGLISH 4-STEP PROGRESS
  // -------------------------------------------------------------------------
  if (trialStatus !== "idle") {
    const shownText = String(activeClaimText || inputText || "").trim();
    const progress = getPlainProgressState(activePhase, trialStatus, trialState);

    return (
      <section
        aria-label="Trial Statement and 4-Step Progress"
        className="rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6"
      >
        {/* Top Row: Statement Under Trial + Stop / New Trial */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-0.5 text-[11px] font-medium text-zinc-300">
                {mode === "chatbot_audit" ? "AI Answer Audit" : "Claim Check"}
              </span>
              {activeCachedCaseId ? (
                <span className="font-mono text-[11px] text-zinc-500">
                  Instant Demo
                </span>
              ) : null}
            </div>
            <p className="mt-2 text-base font-normal leading-relaxed text-white">
              {shownText || "Statement under courtroom review"}
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {isStreaming ? (
              <button
                type="button"
                onClick={onCancelTrial}
                className="inline-flex items-center gap-1.5 rounded-xl border border-red-500/40 bg-red-500/15 px-3.5 py-2 text-xs font-medium text-red-200 transition hover:bg-red-500/25"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={onNewTrial}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/12 bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-zinc-200 transition hover:border-white/25 hover:text-white"
              >
                <Plus className="h-3.5 w-3.5" />
                New Trial
              </button>
            )}
          </div>
        </div>

        {/* Plain-English 4-Step Progress Bar */}
        <div className="mt-5 border-t border-white/[0.07] pt-5">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {PLAIN_PROGRESS_STEPS.map((step) => {
              const isDone = progress.activeStep > step.num;
              const isCurrent =
                progress.activeStep === step.num && trialStatus === "streaming";

              return (
                <div
                  key={step.key}
                  className={`flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-xs transition ${
                    isCurrent
                      ? "border-white/30 bg-white/[0.07] text-white"
                      : isDone
                      ? "border-white/[0.08] bg-[#060608]/60 text-zinc-300"
                      : "border-white/[0.05] bg-[#060608]/30 text-zinc-500"
                  }`}
                >
                  <span
                    className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full font-mono text-[10px] ${
                      isDone
                        ? "bg-emerald-500/20 text-emerald-300"
                        : isCurrent
                        ? "bg-white text-[#060608] font-semibold"
                        : "bg-white/[0.06] text-zinc-500"
                    }`}
                  >
                    {isDone ? <Check className="h-3 w-3" /> : step.num}
                  </span>
                  <span className="truncate font-medium">{step.label}</span>
                </div>
              );
            })}
          </div>

          {/* Crisp Live Status Sentence + Jump to Agent Room */}
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs text-zinc-400">
              {isStreaming ? (
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-white" />
              ) : (
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />
              )}
              <span>{progress.sentence}</span>
            </div>

            {onOpenAgentRoom ? (
              <button
                type="button"
                onClick={() => onOpenAgentRoom("all")}
                className="inline-flex items-center gap-1 text-xs font-medium text-zinc-300 transition hover:text-white"
              >
                Watch Agents Live
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
        </div>
      </section>
    );
  }

  // -------------------------------------------------------------------------
  // IDLE SCREEN (Focused, Spacious & Immediately Understandable)
  // -------------------------------------------------------------------------
  return (
    <section
      aria-label="Start a Fact-Checking Trial"
      className="mx-auto max-w-3xl space-y-6 pb-8 pt-6 sm:pt-12"
    >
      {/* Centered Headline & 1-Line Plain Subtitle */}
      <div className="mx-auto max-w-2xl text-center">
        <div className="mb-4 inline-flex items-center justify-center">
          <AgentAvatar role="hero" size="lg" className="opacity-85" />
        </div>

        <h1 className="text-3xl font-medium tracking-tight text-white sm:text-5xl sm:leading-[1.12]">
          Put any claim or{" "}
          <span className="font-serif italic font-normal text-zinc-200">
            AI answer
          </span>{" "}
          on trial.
        </h1>

        <p className="mx-auto mt-3.5 max-w-xl text-sm leading-relaxed text-zinc-400 sm:text-base">
          Two AI lawyers debate with live sources, code catches lies in real
          time, and 3 blind AI models deliver the verdict.
        </p>
      </div>

      {/* Simple Minimalist Input Card */}
      <form
        onSubmit={handleSubmit}
        className="mx-auto max-w-2xl rounded-2xl border border-white/[0.08] bg-[#0d0e12] p-6 transition focus-within:border-white/20"
      >
        {/* Two Clear Mode Pills */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] pb-4">
          <div
            role="tablist"
            aria-label="Input Mode"
            className="inline-flex rounded-xl border border-white/[0.08] bg-[#060608] p-1"
          >
            {MODE_OPTIONS.map((opt) => {
              const Icon = opt.Icon;
              const selected = mode === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => onModeChange(opt.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                    selected
                      ? "bg-white text-[#060608]"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {opt.label}
                </button>
              );
            })}
          </div>

          <span className="text-xs text-zinc-500">{activeModeMeta.hint}</span>
        </div>

        {/* Clean Textarea */}
        <div className="mt-4">
          <textarea
            ref={composerInputRef}
            rows={mode === "chatbot_audit" ? 4 : 3}
            value={inputText}
            onChange={(e) => onInputTextChange(e.target.value)}
            onKeyDown={handleKeyDown}
            maxLength={6000}
            placeholder={activeModeMeta.placeholder}
            className="w-full resize-none bg-transparent text-sm leading-relaxed text-white placeholder-zinc-500 focus:outline-none sm:text-[15px]"
          />
        </div>

        {/* Bottom Action Row */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.07] pt-4">
          <span
            className={`font-mono text-[11px] ${
              trimmedLen > 0 && trimmedLen < 8
                ? "text-red-400"
                : "text-zinc-500"
            }`}
          >
            {trimmedLen > 0
              ? `${trimmedLen} / 6000${
                  trimmedLen < 8 ? " (at least 8 characters)" : ""
                }`
              : "⌘/Ctrl + Enter to run"}
          </span>

          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex items-center gap-2 rounded-xl bg-white px-5 py-2.5 text-xs font-medium text-[#060608] transition hover:bg-zinc-200 disabled:cursor-not-allowed disabled:bg-white/15 disabled:text-zinc-500"
          >
            Start Trial
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </form>

      {/* 3 Instant Demo Cases (Single-Row Clean Clickable Cards) */}
      <div className="mx-auto max-w-2xl space-y-2.5">
        <div className="flex items-center justify-between px-1">
          <span className="text-xs font-medium text-zinc-400">
            Or try an instant demo case (zero wait):
          </span>
          {casesLoading || wakingBackend ? (
            <span className="font-mono text-[11px] text-zinc-500">
              {wakingBackend ? "Waking courtroom server..." : "Loading demos..."}
            </span>
          ) : cachedCases.length === 0 ? (
            <span className="font-mono text-[11px] text-zinc-600">
              Waiting for courtroom server...
            </span>
          ) : null}
        </div>

        {cachedCases.length > 0 ? (
          <div className="space-y-2">
            {cachedCases.map((c) => {
              const plain = formatInstantCaseLabel(c);
              return (
                <button
                  key={c.case_id}
                  type="button"
                  onClick={() => handleInstantCaseClick(c)}
                  className="group flex w-full items-center justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0d0e12] px-4 py-3 text-left transition hover:border-white/25 hover:bg-[#121319]"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="rounded-md border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[11px] text-zinc-400">
                      {c.mode === "chatbot_audit" ? "AI Audit" : "Claim"}
                    </span>
                    <span className="truncate text-sm font-medium text-zinc-200 group-hover:text-white">
                      {plain.label}
                    </span>
                  </div>

                  <span className="inline-flex shrink-0 items-center gap-1 text-xs text-zinc-500 transition group-hover:text-white">
                    Run
                    <ArrowRight className="h-3.5 w-3.5" />
                  </span>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      {/* Expandable 1-Row "How It Works" Explainer Strip */}
      <div className="mx-auto max-w-2xl rounded-2xl border border-white/[0.08] bg-[#0d0e12]/75 px-5 py-3.5">
        <button
          type="button"
          onClick={() => setHowOpen((v) => !v)}
          aria-expanded={howOpen}
          className="flex w-full items-center justify-between text-left text-xs font-medium text-zinc-300 transition hover:text-white"
        >
          <span className="inline-flex items-center gap-2">
            <HelpCircle className="h-3.5 w-3.5 text-zinc-400" />
            How It Works
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 text-zinc-500 transition-transform ${
              howOpen ? "rotate-180" : ""
            }`}
          />
        </button>

        {howOpen ? (
          <div className="mt-3.5 grid grid-cols-1 gap-3 border-t border-white/[0.06] pt-3.5 sm:grid-cols-3">
            {HOW_IT_WORKS_STEPS.map((line) => (
              <p
                key={line}
                className="text-xs leading-relaxed text-zinc-400"
              >
                {line}
              </p>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}
