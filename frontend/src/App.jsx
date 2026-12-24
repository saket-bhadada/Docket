import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import {
  API_BASE,
  fetchCachedCases,
  fetchHealth,
  isLocalhostApiOnRemoteHost,
} from "./api/client.js";
import { useTrialStream } from "./hooks/useTrialStream.js";
import { buildAgentTranscript } from "./utils/agentTranscript.js";
import CaseInputBar from "./components/CaseInputBar.jsx";
import VerdictMeter from "./components/VerdictMeter.jsx";
import EvidenceBoard from "./components/EvidenceBoard.jsx";
import ObjectionOverlay from "./components/ObjectionOverlay.jsx";
import AgentRoomView from "./components/AgentRoomView.jsx";
import BenchmarkView from "./components/BenchmarkView.jsx";

const DEFAULT_DEMO_FALLBACK = {
  case_id: "case_1_coffee_context",
  mode: "claim",
  input_text:
    "A major study proved that drinking 4 cups of coffee a day causes a 30% reduction in all-cause mortality.",
};

function viewFromLocation() {
  if (typeof window === "undefined") return "courtroom";
  const cleanPath = window.location.pathname.replace(/\/+$/, "");
  if (cleanPath === "/benchmark") return "benchmark";
  if (cleanPath === "/agents") return "agents";
  return "courtroom";
}

export default function App() {
  const [activeTab, setActiveTab] = useState(viewFromLocation); // "courtroom" | "agents" | "benchmark"
  const [agentFilterPreset, setAgentFilterPreset] = useState("all");
  const [agentFilterSyncKey, setAgentFilterSyncKey] = useState(0);
  const [draftMode, setDraftMode] = useState("claim");
  const [draftInput, setDraftInput] = useState("");
  const [hoveredExhibitId, setHoveredExhibitId] = useState(null);
  const [wakingBackend, setWakingBackend] = useState(false);
  const [casesRefreshKey, setCasesRefreshKey] = useState(0);
  const [healthInfo, setHealthInfo] = useState({
    checked: false,
    online: false,
    phase: null,
  });

  const composerInputRef = useRef(null);

  const {
    state,
    startTrial,
    cancelTrial,
    resetTrial,
    dismissObjectionBanner,
    openDiffDrawer,
    closeDiffDrawer,
    togglePullExhibit,
    toggleReinstateExhibit,
    resetCounterfactuals,
    runStressTest,
  } = useTrialStream();

  const { counts: agentCounts } = useMemo(
    () => buildAgentTranscript(state),
    [state]
  );
  const totalAgentMessages = agentCounts.all || 0;

  const switchTab = useCallback((nextView, presetFilter = null) => {
    const normalized =
      nextView === "benchmark"
        ? "benchmark"
        : nextView === "agents"
        ? "agents"
        : "courtroom";

    if (normalized === "agents" && presetFilter) {
      setAgentFilterPreset(presetFilter);
      setAgentFilterSyncKey((k) => k + 1);
    }

    setActiveTab(normalized);

    if (typeof window !== "undefined") {
      const targetPath =
        normalized === "benchmark"
          ? "/benchmark"
          : normalized === "agents"
          ? "/agents"
          : "/";
      if (window.location.pathname !== targetPath) {
        window.history.pushState({}, "", targetPath);
      }
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const handlePopState = () => {
      setActiveTab(viewFromLocation());
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  // Render Free-Tier Cold-Start Resilience (3s notice + 4s x 15 retries + auto /api/cases refresh)
  useEffect(() => {
    if (isLocalhostApiOnRemoteHost()) {
      console.error(
        `PERJURY misconfiguration: VITE_API_BASE_URL is not set for remote host (${API_BASE}). Set VITE_API_BASE_URL in Vercel Environment Variables and redeploy without build cache.`
      );
      setWakingBackend(false);
      setHealthInfo({
        checked: true,
        online: false,
        phase: null,
      });
      return undefined;
    }

    let cancelled = false;
    let retryTimer = null;
    const activeController = { current: null };
    const MAX_RETRIES = 15;
    const RETRY_INTERVAL_MS = 4000;

    const coldStartTimer = setTimeout(() => {
      if (!cancelled) {
        setWakingBackend(true);
      }
    }, 3000);

    const probeHealth = async (attempt) => {
      const controller = new AbortController();
      activeController.current = controller;

      try {
        const data = await fetchHealth({
          signal: controller.signal,
          timeoutMs: 12000,
        });
        if (cancelled) return;
        if (data?.status !== "ok") {
          throw new Error("Backend not ready");
        }
        clearTimeout(coldStartTimer);
        setWakingBackend(false);
        setHealthInfo({
          checked: true,
          online: true,
          phase: data?.phase ?? null,
        });
        setCasesRefreshKey((k) => k + 1);
      } catch {
        if (cancelled) return;
        clearTimeout(coldStartTimer);
        if (attempt < MAX_RETRIES) {
          setWakingBackend(true);
          retryTimer = setTimeout(() => {
            if (!cancelled) {
              probeHealth(attempt + 1);
            }
          }, RETRY_INTERVAL_MS);
        } else {
          setWakingBackend(false);
          setHealthInfo({
            checked: true,
            online: false,
            phase: null,
          });
        }
      }
    };

    probeHealth(0);

    // Periodic 10-minute keep-alive ping while tab is open and visible
    const keepAliveTimer = setInterval(() => {
      if (
        cancelled ||
        (typeof document !== "undefined" && document.hidden)
      ) {
        return;
      }
      fetchHealth({ timeoutMs: 10000 })
        .then((data) => {
          if (!cancelled && data?.status === "ok") {
            setHealthInfo((prev) =>
              prev.online
                ? prev
                : { checked: true, online: true, phase: data?.phase ?? null }
            );
          }
        })
        .catch(() => {
          // Silent background keep-alive retry on next tick
        });
    }, 10 * 60 * 1000);

    return () => {
      cancelled = true;
      clearTimeout(coldStartTimer);
      clearInterval(keepAliveTimer);
      if (retryTimer !== null) {
        clearTimeout(retryTimer);
      }
      activeController.current?.abort();
    };
  }, []);

  const handleNewTrial = useCallback(() => {
    resetTrial();
    setHoveredExhibitId(null);
    switchTab("courtroom");
    if (typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setTimeout(() => {
      composerInputRef.current?.focus();
    }, 60);
  }, [resetTrial, switchTab]);

  const handleOpenAgentRoom = useCallback(
    (filterId = "all") => {
      switchTab("agents", filterId);
      if (typeof window !== "undefined") {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    },
    [switchTab]
  );

  const handleRunInstantDemoInAgentRoom = useCallback(async () => {
    let chosen = DEFAULT_DEMO_FALLBACK;
    try {
      const list = await fetchCachedCases();
      if (Array.isArray(list) && list.length > 0) {
        chosen = list[0];
      }
    } catch {
      // Fall back to case_1_coffee_context metadata
    }
    setDraftMode(chosen.mode);
    setDraftInput(chosen.input_text);
    switchTab("agents", "all");
    startTrial({
      mode: chosen.mode,
      inputText: chosen.input_text,
      cachedCaseId: chosen.case_id,
    });
  }, [startTrial, switchTab]);

  const handleTryFromBenchmark = useCallback(
    ({ mode = "claim", inputText = "" }) => {
      const safeMode = mode === "chatbot_audit" ? "chatbot_audit" : "claim";
      setDraftMode(safeMode);
      setDraftInput(inputText);
      switchTab("courtroom");
      if (typeof window !== "undefined") {
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
      startTrial({
        mode: safeMode,
        inputText,
        cachedCaseId: null,
      });
    },
    [startTrial, switchTab]
  );

  const isStreaming = state.status === "streaming";
  const isIdle = state.status === "idle";
  const effectiveMode = isIdle ? draftMode : state.mode || draftMode;

  const handleRetryHealth = useCallback(async () => {
    if (wakingBackend || healthInfo.online) return;
    setWakingBackend(true);
    try {
      const data = await fetchHealth({ timeoutMs: 12000 });
      if (data?.status === "ok") {
        setHealthInfo({
          checked: true,
          online: true,
          phase: data?.phase ?? null,
        });
        setCasesRefreshKey((k) => k + 1);
      } else {
        setHealthInfo({
          checked: true,
          online: false,
          phase: null,
        });
      }
    } catch {
      setHealthInfo({
        checked: true,
        online: false,
        phase: null,
      });
    } finally {
      setWakingBackend(false);
    }
  }, [healthInfo.online, wakingBackend]);

  const statusTooltip = wakingBackend
    ? `Waking courtroom server (${API_BASE})...`
    : !healthInfo.checked
    ? `Checking courtroom server (${API_BASE})...`
    : healthInfo.online
    ? `Server Online (${API_BASE})`
    : `Server Offline (${API_BASE}) — click to retry`;

  return (
    <div className="courtroom-backdrop min-h-screen bg-[#060608] text-zinc-200">
      {/* Minimalist Top Bar (max-w-5xl centered, 3-View Segmented Switcher) */}
      <header className="sticky top-0 z-40 border-b border-white/[0.08] bg-[#060608]/90 backdrop-blur-xl">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-6">
          {/* Left: Wordmark + Server Status */}
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => switchTab("courtroom")}
              className="group inline-flex items-center gap-2 text-left focus:outline-none"
            >
              <span className="font-mono text-sm text-zinc-500 transition group-hover:text-white">
                \\
              </span>
              <span className="text-sm font-semibold tracking-tight text-white">
                PERJURY
              </span>
            </button>

            {healthInfo.checked && !healthInfo.online && !wakingBackend ? (
              <button
                type="button"
                onClick={handleRetryHealth}
                title={statusTooltip}
                className="inline-flex items-center gap-1.5 rounded-full border border-red-500/30 bg-[#0d0e12] px-2.5 py-0.5 font-mono text-[10px] text-zinc-300 transition hover:border-red-400/60 hover:text-white"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-red-500" />
                <span className="hidden sm:inline">Offline · Retry</span>
              </button>
            ) : (
              <span
                title={statusTooltip}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] transition ${
                  wakingBackend
                    ? "border-white/15 bg-white/[0.06] text-zinc-200"
                    : "border-white/[0.08] bg-[#0d0e12] text-zinc-400"
                }`}
              >
                {wakingBackend ? (
                  <Loader2 className="h-2.5 w-2.5 animate-spin text-zinc-300" />
                ) : (
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      !healthInfo.checked
                        ? "animate-pulse bg-amber-400"
                        : "bg-emerald-400"
                    }`}
                  />
                )}
                <span className={wakingBackend ? "inline" : "hidden sm:inline"}>
                  {wakingBackend
                    ? "Waking courtroom server..."
                    : !healthInfo.checked
                    ? "Sync"
                    : "Live"}
                </span>
              </span>
            )}
          </div>

          {/* Center: Clean 3-View Segmented Switcher */}
          <nav
            aria-label="Primary Views"
            className="inline-flex items-center rounded-xl border border-white/[0.08] bg-[#0d0e12] p-1"
          >
            <button
              type="button"
              onClick={() => switchTab("courtroom")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                activeTab === "courtroom"
                  ? "bg-white text-[#060608]"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Verdict &amp; Evidence
            </button>

            <button
              type="button"
              onClick={() => switchTab("agents", "all")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                activeTab === "agents"
                  ? "bg-white text-[#060608]"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              <span>Agent Room</span>
              {totalAgentMessages > 0 ? (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 font-mono text-[10px] ${
                    activeTab === "agents"
                      ? "bg-[#060608]/15 text-[#060608]"
                      : "bg-white/[0.08] text-zinc-200"
                  }`}
                >
                  {isStreaming ? (
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                  ) : null}
                  {totalAgentMessages}
                </span>
              ) : null}
            </button>

            <button
              type="button"
              onClick={() => switchTab("benchmark")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                activeTab === "benchmark"
                  ? "bg-white text-[#060608]"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Benchmark
            </button>
          </nav>

          {/* Right: Quick New Trial Action */}
          <div className="hidden items-center sm:flex">
            <button
              type="button"
              onClick={handleNewTrial}
              className="rounded-xl border border-white/12 bg-[#0d0e12] px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/25 hover:text-white"
            >
              New Trial
            </button>
          </div>
        </div>
      </header>

      {/* Spacious Single-Column Main Stage (max-w-5xl, gap-6) */}
      <main className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6">
        {activeTab === "benchmark" ? (
          <BenchmarkView
            onTryInCourtroom={handleTryFromBenchmark}
            onBackToCourtroom={() => switchTab("courtroom")}
          />
        ) : activeTab === "agents" ? (
          <AgentRoomView
            trialState={state}
            initialFilter={agentFilterPreset}
            filterSyncKey={agentFilterSyncKey}
            onInspectExhibit={openDiffDrawer}
            onRunInstantDemo={handleRunInstantDemoInAgentRoom}
            onJumpToEvidence={() => switchTab("courtroom")}
          />
        ) : (
          <>
            {/* 1. Idle Screen OR Active Statement + Plain-English 4-Step Progress Bar */}
            <CaseInputBar
              trialStatus={state.status}
              trialState={state}
              activeClaimText={state.inputText}
              composerInputRef={composerInputRef}
              mode={effectiveMode}
              onModeChange={setDraftMode}
              inputText={draftInput}
              onInputTextChange={setDraftInput}
              isStreaming={isStreaming}
              activePhase={state.activePhase}
              activeCachedCaseId={state.cachedCaseId}
              backendOnline={healthInfo.online}
              wakingBackend={wakingBackend}
              casesRefreshKey={casesRefreshKey}
              onStartTrial={startTrial}
              onCancelTrial={cancelTrial}
              onNewTrial={handleNewTrial}
              onOpenAgentRoom={handleOpenAgentRoom}
            />

            {/* Stream Error Alert */}
            {state.status === "error" && state.error ? (
              <div
                role="alert"
                className="flex items-start gap-3 rounded-2xl border border-red-500/35 bg-red-950/20 p-4 text-red-100"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
                <div className="text-xs leading-relaxed">
                  <span className="font-mono font-medium uppercase text-red-300">
                    [{state.error.code}]{" "}
                  </span>
                  {state.error.message}
                </div>
              </div>
            ) : null}

            {/* Active / Completed Trial Views */}
            {!isIdle ? (
              <>
                {/* 2. Clean Verdict Card (Top Focal Point) */}
                <VerdictMeter
                  meterScore={state.meterScore}
                  originalMeterScore={state.originalMeterScore}
                  ruling={state.ruling}
                  originalRuling={state.originalRuling}
                  jurorVotes={state.jurorVotes}
                  reVoteResult={state.reVoteResult}
                  isReVoting={state.isReVoting}
                  credibility={state.credibility}
                  totalDurationMs={state.totalDurationMs}
                  status={state.status}
                  onResetCounterfactuals={resetCounterfactuals}
                  onOpenAgentRoom={handleOpenAgentRoom}
                />

                {/* 3. Minimalist Evidence & "What-If" Lab + Fragility Stress Test */}
                <EvidenceBoard
                  sources={state.sources}
                  exhibits={state.exhibits}
                  status={state.status}
                  hasRuling={Boolean(state.ruling)}
                  hoveredExhibitId={hoveredExhibitId}
                  onHoverExhibit={setHoveredExhibitId}
                  onInspectExhibit={openDiffDrawer}
                  exhibitBadges={state.exhibitBadges}
                  removedExhibitIds={state.removedExhibitIds}
                  reinstatedExhibitIds={state.reinstatedExhibitIds}
                  isReVoting={state.isReVoting}
                  counterfactualError={state.counterfactualError}
                  onTogglePullExhibit={togglePullExhibit}
                  onToggleReinstateExhibit={toggleReinstateExhibit}
                  onResetCounterfactuals={resetCounterfactuals}
                  isStressTesting={state.isStressTesting}
                  stressTestResult={state.stressTestResult}
                  onRunStressTest={runStressTest}
                />
              </>
            ) : null}
          </>
        )}
      </main>

      {/* Non-Blocking OBJECTION Toast & ±500-Char Context Diff Drawer (active on both Verdict & Agent Room views) */}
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
