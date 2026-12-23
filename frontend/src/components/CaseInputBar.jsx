import React, { useEffect, useState } from "react";
import {
  Bot,
  FileSearch,
  Gavel,
  Loader2,
  Sparkles,
  Square,
  Zap,
} from "lucide-react";
import { fetchCachedCases } from "../api/client.js";

const PLACEHOLDERS = {
  claim:
    'Enter a viral claim, headline, or study takeaway to put on trial — e.g. "A major study proved that drinking 4 cups of coffee a day causes a 30% reduction in all-cause mortality."',
  chatbot_audit:
    'Paste a raw AI chatbot answer (including any Markdown links or https:// citations) to indict it on the defence stand — e.g. "According to NASA (https://science.nasa.gov/mission/webb/), the James Webb Space Telescope orbits Earth at 540 km..."',
};

export default function CaseInputBar({
  mode,
  onModeChange,
  inputText,
  onInputTextChange,
  isStreaming,
  activePhase,
  phaseMessage,
  activeCachedCaseId,
  backendOnline,
  onStartTrial,
  onCancelTrial,
}) {
  const [cachedCases, setCachedCases] = useState([]);
  const [casesLoading, setCasesLoading] = useState(true);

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
  }, [backendOnline]);

  const trimmedLen = String(inputText || "").trim().length;
  const canSubmit = trimmedLen >= 8 && trimmedLen <= 6000 && !isStreaming;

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

  return (
    <section className="rounded-xl border border-court-border bg-court-panel/95 p-4 shadow-xl backdrop-blur-sm sm:p-5">
      {/* Mode Switcher + Live Phase Status */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="inline-flex rounded-lg border border-court-border bg-court-bg p-1"
          role="tablist"
          aria-label="Trial Mode"
        >
          <button
            type="button"
            role="tab"
            aria-selected={mode === "claim"}
            onClick={() => onModeChange("claim")}
            disabled={isStreaming}
            className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold tracking-wide transition ${
              mode === "claim"
                ? "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/40"
                : "text-slate-400 hover:text-slate-200"
            } disabled:cursor-not-allowed disabled:opacity-60`}
          >
            <FileSearch className="h-3.5 w-3.5" />
            Claim Mode
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "chatbot_audit"}
            onClick={() => onModeChange("chatbot_audit")}
            disabled={isStreaming}
            className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold tracking-wide transition ${
              mode === "chatbot_audit"
                ? "bg-red-500/15 text-red-300 ring-1 ring-red-500/40"
                : "text-slate-400 hover:text-slate-200"
            } disabled:cursor-not-allowed disabled:opacity-60`}
          >
            <Bot className="h-3.5 w-3.5" />
            Chatbot Audit Mode
          </button>
        </div>

        {/* Live phase badge */}
        <div className="flex items-center gap-2">
          {isStreaming ? (
            <span className="inline-flex items-center gap-2 rounded-full border border-amber-500/35 bg-amber-500/10 px-3 py-1 font-mono text-xs text-amber-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span className="uppercase">{activePhase}</span>
              {phaseMessage ? (
                <span className="hidden text-amber-200/80 md:inline">
                  — {phaseMessage}
                </span>
              ) : null}
            </span>
          ) : phaseMessage ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-court-border bg-court-bg px-3 py-1 font-mono text-xs text-slate-400">
              {phaseMessage}
            </span>
          ) : (
            <span className="font-mono text-xs text-slate-500">
              {mode === "chatbot_audit"
                ? "Extracts cited URLs + cross-checks independent web evidence"
                : "Keyless DDGS + Wikipedia Discovery · 4-Tier Perjury Bailiff"}
            </span>
          )}
        </div>
      </div>

      {/* Statement Input Form */}
      <form onSubmit={handleSubmit} className="mt-3.5">
        <div className="relative">
          <textarea
            rows={mode === "chatbot_audit" ? 3 : 2}
            value={inputText}
            onChange={(e) => onInputTextChange(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isStreaming}
            maxLength={6000}
            placeholder={PLACEHOLDERS[mode] || PLACEHOLDERS.claim}
            className="w-full resize-y rounded-lg border border-court-border bg-court-bg px-4 py-3 text-sm leading-relaxed text-slate-100 placeholder-slate-500 transition focus:border-amber-500/60 focus:outline-none focus:ring-1 focus:ring-amber-500/40 disabled:opacity-70"
          />
        </div>

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 font-mono text-xs">
            <span
              className={
                trimmedLen > 0 && trimmedLen < 8
                  ? "text-red-400"
                  : "text-slate-500"
              }
            >
              {trimmedLen} / 6000 chars
              {trimmedLen > 0 && trimmedLen < 8
                ? " (minimum 8 chars required)"
                : ""}
            </span>
            <span className="hidden text-slate-600 sm:inline">
              Ctrl/⌘ + Enter to convene
            </span>
          </div>

          <div className="flex items-center gap-2.5">
            {isStreaming ? (
              <button
                type="button"
                onClick={onCancelTrial}
                className="inline-flex items-center gap-2 rounded-lg border border-red-500/50 bg-red-500/15 px-4 py-2 text-xs font-semibold uppercase tracking-wider text-red-200 transition hover:bg-red-500/25"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Abort Trial
              </button>
            ) : (
              <button
                type="submit"
                disabled={!canSubmit}
                className="inline-flex items-center gap-2 rounded-lg border border-amber-500/50 bg-gradient-to-r from-amber-500/25 via-amber-500/20 to-amber-600/25 px-5 py-2 text-xs font-bold uppercase tracking-wider text-amber-200 shadow-amber-glow transition hover:border-amber-400 hover:from-amber-500/35 hover:to-amber-500/30 disabled:cursor-not-allowed disabled:border-court-border disabled:bg-none disabled:bg-court-elevated disabled:text-slate-500 disabled:shadow-none"
              >
                <Gavel className="h-4 w-4 text-amber-400" />
                Convene Trial
              </button>
            )}
          </div>
        </div>
      </form>

      {/* 3 Instant Case Files Strip */}
      <div className="mt-4 border-t border-court-border/80 pt-3.5">
        <div className="mb-2.5 flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Zap className="h-3.5 w-3.5 text-amber-400" />
            Instant Case Files (Zero-Latency Courtroom Replay)
          </span>
          {casesLoading ? (
            <span className="font-mono text-[11px] text-slate-500">
              Loading docket presets...
            </span>
          ) : cachedCases.length === 0 ? (
            <span className="font-mono text-[11px] text-slate-500">
              Start FastAPI backend on :8000 to load GET /api/cases
            </span>
          ) : null}
        </div>

        {cachedCases.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
            {cachedCases.map((c) => {
              const isSelected = activeCachedCaseId === c.case_id;
              const isAudit = c.mode === "chatbot_audit";
              return (
                <button
                  key={c.case_id}
                  type="button"
                  onClick={() => handleInstantCaseClick(c)}
                  className={`group flex flex-col justify-between rounded-lg border p-3 text-left transition ${
                    isSelected
                      ? "border-amber-500/60 bg-amber-500/10 ring-1 ring-amber-500/30"
                      : "border-court-border bg-court-bg/80 hover:border-slate-600 hover:bg-court-elevated/80"
                  }`}
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                          isAudit
                            ? "bg-red-500/15 text-red-300 ring-1 ring-red-500/30"
                            : "bg-slate-800 text-slate-300 ring-1 ring-slate-700"
                        }`}
                      >
                        {isAudit ? "Chatbot Audit" : "Claim"}
                      </span>

                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                          c.verdict_preview === "SUPPORTED"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : c.verdict_preview === "REFUTED"
                            ? "bg-red-500/15 text-red-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {c.verdict_preview}
                      </span>
                    </div>

                    <h3 className="mt-2 font-display text-sm font-bold text-slate-100 group-hover:text-amber-200">
                      {c.title}
                    </h3>
                    {c.subtitle ? (
                      <p className="mt-0.5 line-clamp-1 text-xs text-slate-400">
                        {c.subtitle}
                      </p>
                    ) : null}
                  </div>

                  <div className="mt-2.5 flex items-center justify-between gap-2 pt-1">
                    <span className="inline-flex items-center gap-1 rounded bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-medium text-amber-300 ring-1 ring-amber-500/25">
                      <Sparkles className="h-2.5 w-2.5" />
                      {c.highlight_badge}
                    </span>
                    <span className="font-mono text-[10px] text-slate-500 group-hover:text-amber-300">
                      Replay →
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>
    </section>
  );
}
