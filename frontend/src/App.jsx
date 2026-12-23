import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  Gavel,
  Scale,
} from "lucide-react";
import { API_BASE, fetchHealth } from "./api/client.js";
import { useTrialStream } from "./hooks/useTrialStream.js";
import CaseInputBar from "./components/CaseInputBar.jsx";
import VerdictMeter from "./components/VerdictMeter.jsx";
import CounselColumn from "./components/CounselColumn.jsx";
import EvidenceBoard from "./components/EvidenceBoard.jsx";
import ObjectionOverlay from "./components/ObjectionOverlay.jsx";
import VerdictBannerStub from "./components/VerdictBannerStub.jsx";

export default function App() {
  const [activeTab, setActiveTab] = useState("courtroom"); // "courtroom" | "benchmark"
  const [draftMode, setDraftMode] = useState("claim");
  const [draftInput, setDraftInput] = useState("");
  const [hoveredExhibitId, setHoveredExhibitId] = useState(null);
  const [healthInfo, setHealthInfo] = useState({
    checked: false,
    online: false,
    phase: null,
  });

  const {
    state,
    startTrial,
    cancelTrial,
    dismissObjectionBanner,
    openDiffDrawer,
    closeDiffDrawer,
  } = useTrialStream();

  useEffect(() => {
    let cancelled = false;
    fetchHealth()
      .then((data) => {
        if (!cancelled) {
          setHealthInfo({
            checked: true,
            online: data?.status === "ok",
            phase: data?.phase ?? null,
          });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHealthInfo({
            checked: true,
            online: false,
            phase: null,
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const isStreaming = state.status === "streaming";
  const effectiveMode =
    state.status === "idle" ? draftMode : state.mode || draftMode;

  return (
    <div className="courtroom-backdrop min-h-screen text-slate-100">
      {/* Top Courtroom Navigation Bar */}
      <header className="border-b border-court-border bg-[#0b0e15]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          {/* Brand Emblem */}
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-amber-500/40 bg-amber-500/15 shadow-amber-glow">
              <Gavel className="h-5 w-5 text-amber-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-display text-xl font-extrabold tracking-wider text-white sm:text-2xl">
                  PERJURY
                </h1>
                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase tracking-widest text-amber-300 ring-1 ring-amber-500/30">
                  Live Bailiff
                </span>
              </div>
              <p className="text-xs text-slate-400">
                The courtroom where AI gets caught lying
              </p>
            </div>
          </div>

          {/* Center View Switcher Tabs */}
          <nav
            aria-label="Primary Views"
            className="inline-flex rounded-lg border border-court-border bg-court-bg p-1"
          >
            <button
              type="button"
              onClick={() => setActiveTab("courtroom")}
              className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "courtroom"
                  ? "bg-court-elevated text-amber-300 ring-1 ring-amber-500/35"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Scale className="h-3.5 w-3.5" />
              Courtroom
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("benchmark")}
              className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold transition ${
                activeTab === "benchmark"
                  ? "bg-court-elevated text-amber-300 ring-1 ring-amber-500/35"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <BarChart3 className="h-3.5 w-3.5" />
              50-Claim Benchmark
            </button>
          </nav>

          {/* Backend Health Indicator */}
          <div className="flex items-center gap-2">
            <span
              title={`API Base: ${API_BASE}`}
              className="inline-flex items-center gap-2 rounded-full border border-court-border bg-court-panel px-3 py-1 font-mono text-[11px] text-slate-300"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  !healthInfo.checked
                    ? "animate-pulse bg-amber-400"
                    : healthInfo.online
                    ? "bg-emerald-400 shadow-[0_0_8px_rgba(16,185,129,0.85)]"
                    : "bg-red-500"
                }`}
              />
              {!healthInfo.checked
                ? "Checking API..."
                : healthInfo.online
                ? `Backend Online${
                    healthInfo.phase ? ` · Phase ${healthInfo.phase}` : ""
                  }`
                : "Backend Offline"}
            </span>
          </div>
        </div>
      </header>

      {/* Main Content Container */}
      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5 sm:px-6">
        {activeTab === "benchmark" ? (
          <section className="mx-auto my-10 max-w-2xl rounded-xl border border-court-border bg-court-panel/95 p-8 text-center shadow-2xl">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-amber-500/35 bg-amber-500/15">
              <BarChart3 className="h-6 w-6 text-amber-400" />
            </div>
            <h2 className="mt-4 font-display text-2xl font-bold text-slate-100">
              50-Claim Stratified Benchmark
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              Benchmark dashboard arriving in Phase 6 — live API endpoint ready at{" "}
              <code className="rounded bg-court-bg px-1.5 py-0.5 font-mono text-xs text-amber-300">
                GET {API_BASE}/api/benchmark
              </code>
              .
            </p>
            <button
              type="button"
              onClick={() => setActiveTab("courtroom")}
              className="mt-5 inline-flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/15 px-4 py-2 text-xs font-semibold uppercase tracking-wider text-amber-200 transition hover:bg-amber-500/25"
            >
              <Scale className="h-3.5 w-3.5" />
              Return to Courtroom
            </button>
          </section>
        ) : (
          <>
            {/* 1. Statement / Chatbot Audit Input & 3 Instant Case Files */}
            <CaseInputBar
              mode={draftMode}
              onModeChange={setDraftMode}
              inputText={draftInput}
              onInputTextChange={setDraftInput}
              isStreaming={isStreaming}
              activePhase={state.activePhase}
              phaseMessage={state.phaseMessage}
              activeCachedCaseId={state.cachedCaseId}
              backendOnline={healthInfo.online}
              onStartTrial={startTrial}
              onCancelTrial={cancelTrial}
            />

            {/* Stream Error Alert */}
            {state.status === "error" && state.error ? (
              <div
                role="alert"
                className="flex items-start gap-3 rounded-xl border border-red-500/45 bg-red-950/35 px-4 py-3 text-red-100"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                <div className="text-xs leading-relaxed">
                  <span className="font-mono font-bold uppercase text-red-300">
                    [{state.error.code}]{" "}
                  </span>
                  {state.error.message}
                </div>
              </div>
            ) : null}

            {/* 2. Live 50/50 Verdict Meter + Credibility Ledgers */}
            <VerdictMeter
              meterScore={state.meterScore}
              credibility={state.credibility}
              activePhase={state.activePhase}
              status={state.status}
            />

            {/* 3. Split-Screen 3-Column Courtroom Arena */}
            <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-[280px_1fr_280px] xl:grid-cols-[310px_1fr_310px]">
              <CounselColumn
                side="prosecution"
                mode={effectiveMode}
                briefs={state.briefs.prosecution}
                exhibits={state.exhibits}
                isStreaming={isStreaming}
                activePhase={state.activePhase}
                hoveredExhibitId={hoveredExhibitId}
                onHoverExhibit={setHoveredExhibitId}
                onInspectExhibit={openDiffDrawer}
              />

              <EvidenceBoard
                sources={state.sources}
                exhibits={state.exhibits}
                totalSourceChars={state.totalSourceChars}
                status={state.status}
                hoveredExhibitId={hoveredExhibitId}
                onHoverExhibit={setHoveredExhibitId}
                onInspectExhibit={openDiffDrawer}
                exhibitBadges={state.exhibitBadges}
              />

              <CounselColumn
                side="defence"
                mode={effectiveMode}
                briefs={state.briefs.defence}
                exhibits={state.exhibits}
                isStreaming={isStreaming}
                activePhase={state.activePhase}
                hoveredExhibitId={hoveredExhibitId}
                onHoverExhibit={setHoveredExhibitId}
                onInspectExhibit={openDiffDrawer}
              />
            </div>

            {/* 4. Blind 3-Model Jury Strip & Verdict Banner (Phase 5 Stub -> Phase 6 Full Panel) */}
            <VerdictBannerStub
              jurorVotes={state.jurorVotes}
              ruling={state.ruling}
              activePhase={state.activePhase}
              totalDurationMs={state.totalDurationMs}
              onHoverExhibit={setHoveredExhibitId}
            />
          </>
        )}
      </main>

      {/* 5. Flashing OBJECTION Stamp Banner + Slide-Out ±500-Char Context Diff Drawer */}
      <ObjectionOverlay
        activeObjectionBanner={state.activeObjectionBanner}
        inspectedExhibit={state.inspectedExhibit}
        onDismissBanner={dismissObjectionBanner}
        onOpenDiffDrawer={openDiffDrawer}
        onCloseDiffDrawer={closeDiffDrawer}
      />
    </div>
  );
}
