import { useCallback, useEffect, useReducer, useRef } from "react";
import { postReVote, postStressTest, streamTrial } from "../api/client.js";

const PERJURY_BANNER_TIERS = new Set([
  "PERJURY_FABRICATED",
  "PERJURY_CONTEXT_AMPUTATION",
  "PERJURY_OVERREACH",
]);

export const REINSTATABLE_PERJURY_TIERS = new Set([
  "PERJURY_FABRICATED",
  "PERJURY_CONTEXT_AMPUTATION",
]);

export const INITIAL_CREDIBILITY = {
  prosecution: 100,
  defence: 100,
  prosecution_strikes: 0,
  defence_strikes: 0,
};

export const INITIAL_TRIAL_STATE = {
  status: "idle", // "idle" | "streaming" | "complete" | "error"
  trialId: null,
  mode: "claim", // "claim" | "chatbot_audit"
  inputText: "",
  cachedCaseId: null,
  activePhase: "idle", // "idle" | "discovery" | "opening" | "bailiff" | "cross_exam" | "deliberation" | "complete"
  phaseMessage: "",
  sources: [],
  totalSourceChars: 0,
  briefs: {
    prosecution: [],
    defence: [],
  },
  exhibits: [],
  credibility: { ...INITIAL_CREDIBILITY },
  meterScore: 50.0,
  jurorVotes: [],
  ruling: null,
  totalDurationMs: null,
  activeObjectionBanner: null,
  inspectedExhibit: null,
  error: null,
  // Phase 6 counterfactual & fragility stress-test state:
  originalRuling: null,
  originalMeterScore: null,
  originalCredibility: null,
  removedExhibitIds: [],
  reinstatedExhibitIds: [],
  isReVoting: false,
  reVoteResult: null,
  exhibitBadges: {},
  isStressTesting: false,
  stressTestResult: null,
  counterfactualError: null,
};

/**
 * Pure badge merger accumulating discovered KEYSTONE_EVIDENCE and
 * VERDICT_SAVING_OBJECTION badges across manual re-votes and automated stress tests.
 */
export function mergeDiscoveredBadges(
  existingBadges = {},
  { reVoteResponse = null, stressTestResponse = null } = {}
) {
  const next = { ...(existingBadges || {}) };

  if (reVoteResponse?.badges_awarded && typeof reVoteResponse.badges_awarded === "object") {
    for (const [eid, badge] of Object.entries(reVoteResponse.badges_awarded)) {
      if (eid && badge) {
        next[eid] = String(badge);
      }
    }
  }

  if (stressTestResponse) {
    if (Array.isArray(stressTestResponse.keystone_exhibit_ids)) {
      for (const eid of stressTestResponse.keystone_exhibit_ids) {
        if (eid) next[eid] = "KEYSTONE_EVIDENCE";
      }
    }
    if (Array.isArray(stressTestResponse.verdict_saving_objection_ids)) {
      for (const eid of stressTestResponse.verdict_saving_objection_ids) {
        if (eid) next[eid] = "VERDICT_SAVING_OBJECTION";
      }
    }
    if (Array.isArray(stressTestResponse.results)) {
      for (const row of stressTestResponse.results) {
        if (row?.exhibit_id && row?.badge) {
          next[row.exhibit_id] = String(row.badge);
        }
      }
    }
  }

  return next;
}

/**
 * Toggle an ID inside a string list cleanly while preserving insertion order.
 */
export function toggleIdInList(list = [], id) {
  if (!id) return list;
  return list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
}

function upsertExhibit(list, exhibit) {
  if (!exhibit?.exhibit_id) return list;
  const idx = list.findIndex((item) => item.exhibit_id === exhibit.exhibit_id);
  if (idx === -1) return [...list, exhibit];
  const copy = [...list];
  copy[idx] = exhibit;
  return copy;
}

function upsertBrief(sideBriefs, incoming) {
  const idx = sideBriefs.findIndex((b) => b.round === incoming.round);
  if (idx === -1) return [...sideBriefs, incoming];
  const copy = [...sideBriefs];
  copy[idx] = incoming;
  return copy;
}

function upsertVote(votes, vote) {
  if (!vote?.juror_id) return votes;
  const idx = votes.findIndex((v) => v.juror_id === vote.juror_id);
  if (idx === -1) return [...votes, vote];
  const copy = [...votes];
  copy[idx] = vote;
  return copy;
}

export function trialReducer(state, action) {
  switch (action.type) {
    case "START_STREAM": {
      return {
        ...INITIAL_TRIAL_STATE,
        status: "streaming",
        mode: action.payload.mode || "claim",
        inputText: action.payload.inputText || "",
        cachedCaseId: action.payload.cachedCaseId || null,
        activePhase: "discovery",
        phaseMessage: action.payload.cachedCaseId
          ? "Replaying sealed courtroom transcript..."
          : "Convening courtroom & opening Discovery...",
      };
    }

    case "SSE_EVENT": {
      const envelope = action.payload;
      const eventName = envelope?.event;
      const data = envelope?.data || {};
      const nextTrialId = data.trial_id || envelope?.trial_id || state.trialId;

      switch (eventName) {
        case "trial_started":
          return {
            ...state,
            trialId: nextTrialId,
            mode: data.mode || state.mode,
            inputText: data.input_text || state.inputText,
            meterScore:
              typeof data.meter_score === "number" ? data.meter_score : 50.0,
            credibility: data.credibility
              ? { ...INITIAL_CREDIBILITY, ...data.credibility }
              : state.credibility,
            phaseMessage: "Court convened — docket assigned.",
          };

        case "phase_update":
          return {
            ...state,
            trialId: nextTrialId,
            activePhase: data.phase || state.activePhase,
            phaseMessage: data.message || state.phaseMessage,
            meterScore:
              typeof data.meter_score === "number"
                ? data.meter_score
                : state.meterScore,
            credibility: data.credibility
              ? { ...state.credibility, ...data.credibility }
              : state.credibility,
          };

        case "discovery_ready": {
          const sources = Array.isArray(data.sources) ? data.sources : [];
          return {
            ...state,
            trialId: nextTrialId,
            activePhase: "discovery",
            sources,
            totalSourceChars: data.total_chars ?? 0,
            phaseMessage: `Discovery Docket sealed (${sources.length} primary sources).`,
          };
        }

        case "brief_submitted": {
          const side = data.side === "defence" ? "defence" : "prosecution";
          const entry = {
            round: data.round || "opening",
            thesis: data.thesis || "",
            exhibit_count: data.exhibit_count ?? 0,
          };
          return {
            ...state,
            trialId: nextTrialId,
            briefs: {
              ...state.briefs,
              [side]: upsertBrief(state.briefs[side], entry),
            },
          };
        }

        case "exhibit_admitted": {
          const exhibit = data.exhibit;
          return {
            ...state,
            trialId: nextTrialId,
            exhibits: upsertExhibit(state.exhibits, exhibit),
            meterScore:
              typeof data.meter_score === "number"
                ? data.meter_score
                : state.meterScore,
            credibility: data.credibility
              ? { ...state.credibility, ...data.credibility }
              : state.credibility,
          };
        }

        case "objection_strike": {
          const exhibit = data.exhibit;
          const tier = exhibit?.bailiff?.tier;
          const shouldFlashBanner = PERJURY_BANNER_TIERS.has(tier);
          return {
            ...state,
            trialId: nextTrialId,
            exhibits: upsertExhibit(state.exhibits, exhibit),
            meterScore:
              typeof data.meter_score === "number"
                ? data.meter_score
                : state.meterScore,
            credibility: data.credibility
              ? { ...state.credibility, ...data.credibility }
              : state.credibility,
            activeObjectionBanner: shouldFlashBanner
              ? exhibit
              : state.activeObjectionBanner,
          };
        }

        case "meter_update":
          return {
            ...state,
            trialId: nextTrialId,
            meterScore:
              typeof data.meter_score === "number"
                ? data.meter_score
                : state.meterScore,
            credibility: data.credibility
              ? { ...state.credibility, ...data.credibility }
              : state.credibility,
          };

        case "juror_voted":
          return {
            ...state,
            trialId: nextTrialId,
            activePhase: "deliberation",
            jurorVotes: upsertVote(state.jurorVotes, data.vote),
          };

        case "verdict_reached": {
          const ruling = data.ruling || null;
          const votes =
            Array.isArray(ruling?.votes) && ruling.votes.length > 0
              ? ruling.votes
              : state.jurorVotes;
          const lockedMeter =
            typeof ruling?.final_meter_score === "number"
              ? ruling.final_meter_score
              : state.meterScore;
          const lockedCredibility = data.credibility
            ? { ...state.credibility, ...data.credibility }
            : state.credibility;

          return {
            ...state,
            trialId: nextTrialId,
            status: "complete",
            activePhase: "complete",
            phaseMessage: "Verdict locked and entered into the record.",
            ruling,
            originalRuling: ruling,
            originalMeterScore: lockedMeter,
            originalCredibility: { ...lockedCredibility },
            jurorVotes: votes,
            meterScore: lockedMeter,
            credibility: lockedCredibility,
            totalDurationMs:
              typeof data.total_duration_ms === "number"
                ? data.total_duration_ms
                : state.totalDurationMs,
          };
        }

        case "trial_error":
          return {
            ...state,
            trialId: nextTrialId,
            status: "error",
            error: {
              code: data.code || "TRIAL_ERROR",
              message:
                data.message || "An unexpected courtroom stream error occurred.",
              recoverable: Boolean(data.recoverable),
            },
            phaseMessage: data.message || "Trial halted due to error.",
          };

        default:
          return state;
      }
    }

    case "STREAM_COMPLETE": {
      if (state.status !== "streaming") return state;
      return {
        ...state,
        status: "complete",
        activePhase:
          state.activePhase === "deliberation" ? "complete" : state.activePhase,
      };
    }

    case "STREAM_ERROR":
      return {
        ...state,
        status: "error",
        error: action.payload,
        phaseMessage: action.payload?.message || "Connection error.",
      };

    case "CANCEL_STREAM":
      return {
        ...state,
        status: state.exhibits.length > 0 ? "complete" : "idle",
        activePhase: state.exhibits.length > 0 ? state.activePhase : "idle",
        phaseMessage: "Trial stream aborted by user.",
        activeObjectionBanner: null,
      };

    case "RESET_TRIAL":
      return {
        ...INITIAL_TRIAL_STATE,
      };

    case "DISMISS_OBJECTION_BANNER": {
      if (
        action.exhibitId &&
        state.activeObjectionBanner &&
        state.activeObjectionBanner.exhibit_id !== action.exhibitId
      ) {
        return state;
      }
      return {
        ...state,
        activeObjectionBanner: null,
      };
    }

    case "OPEN_DIFF_DRAWER":
      return {
        ...state,
        inspectedExhibit: action.payload || null,
      };

    case "CLOSE_DIFF_DRAWER":
      return {
        ...state,
        inspectedExhibit: null,
      };

    // -----------------------------------------------------------------------
    // Phase 6 Counterfactual Re-Vote & Fragility Stress Test Actions
    // -----------------------------------------------------------------------
    case "REVOTE_START":
      return {
        ...state,
        removedExhibitIds: action.payload.removedExhibitIds,
        reinstatedExhibitIds: action.payload.reinstatedExhibitIds,
        isReVoting: true,
        counterfactualError: null,
      };

    case "REVOTE_SUCCESS": {
      const resp = action.payload;
      const newRuling = resp?.new_ruling || state.ruling;
      const nextVotes =
        Array.isArray(newRuling?.votes) && newRuling.votes.length > 0
          ? newRuling.votes
          : state.jurorVotes;
      const nextMeter =
        typeof newRuling?.final_meter_score === "number"
          ? newRuling.final_meter_score
          : state.meterScore;

      return {
        ...state,
        isReVoting: false,
        reVoteResult: resp,
        ruling: newRuling,
        jurorVotes: nextVotes,
        meterScore: nextMeter,
        exhibitBadges: mergeDiscoveredBadges(state.exhibitBadges, {
          reVoteResponse: resp,
        }),
        counterfactualError: null,
      };
    }

    case "REVOTE_ERROR":
      return {
        ...state,
        isReVoting: false,
        removedExhibitIds: action.payload.prevRemoved,
        reinstatedExhibitIds: action.payload.prevReinstated,
        counterfactualError: action.payload.message,
      };

    case "RESET_COUNTERFACTUALS": {
      const restoredRuling = state.originalRuling || state.ruling;
      const restoredVotes =
        Array.isArray(restoredRuling?.votes) && restoredRuling.votes.length > 0
          ? restoredRuling.votes
          : state.jurorVotes;
      const restoredMeter =
        typeof state.originalMeterScore === "number"
          ? state.originalMeterScore
          : state.meterScore;

      return {
        ...state,
        removedExhibitIds: [],
        reinstatedExhibitIds: [],
        isReVoting: false,
        reVoteResult: null,
        counterfactualError: null,
        ruling: restoredRuling,
        jurorVotes: restoredVotes,
        meterScore: restoredMeter,
      };
    }

    case "STRESS_TEST_START":
      return {
        ...state,
        isStressTesting: true,
        counterfactualError: null,
      };

    case "STRESS_TEST_SUCCESS": {
      const st = action.payload;
      return {
        ...state,
        isStressTesting: false,
        stressTestResult: st,
        exhibitBadges: mergeDiscoveredBadges(state.exhibitBadges, {
          stressTestResponse: st,
        }),
        counterfactualError: null,
      };
    }

    case "STRESS_TEST_ERROR":
      return {
        ...state,
        isStressTesting: false,
        counterfactualError: action.payload,
      };

    default:
      return state;
  }
}

export function useTrialStream() {
  const [state, dispatch] = useReducer(trialReducer, INITIAL_TRIAL_STATE);
  const abortRef = useRef(null);
  const stateRef = useRef(state);
  const sessionTokenRef = useRef(0);
  stateRef.current = state;

  // Auto-dismiss flashing OBJECTION banner after ~2.45s without clearing a newer objection
  useEffect(() => {
    const active = state.activeObjectionBanner;
    if (!active) return undefined;
    const timer = setTimeout(() => {
      dispatch({
        type: "DISMISS_OBJECTION_BANNER",
        exhibitId: active.exhibit_id,
      });
    }, 2450);
    return () => clearTimeout(timer);
  }, [state.activeObjectionBanner]);

  // Abort open stream on unmount
  useEffect(() => {
    return () => {
      if (abortRef.current) {
        abortRef.current.abort();
      }
    };
  }, []);

  const startTrial = useCallback(
    async ({ mode = "claim", inputText, cachedCaseId = null }) => {
      const trimmed = String(inputText || "").trim();
      if (trimmed.length < 8) {
        dispatch({
          type: "STREAM_ERROR",
          payload: {
            code: "VALIDATION_ERROR",
            message: "Statement on trial must be at least 8 characters.",
            recoverable: true,
          },
        });
        return;
      }

      if (abortRef.current) {
        abortRef.current.abort();
      }
      const controller = new AbortController();
      abortRef.current = controller;
      sessionTokenRef.current += 1;

      dispatch({
        type: "START_STREAM",
        payload: { mode, inputText: trimmed, cachedCaseId },
      });

      await streamTrial({
        mode,
        input_text: trimmed,
        cached_case_id: cachedCaseId,
        signal: controller.signal,
        onEvent: (envelope) => {
          dispatch({ type: "SSE_EVENT", payload: envelope });
        },
        onError: (errPayload) => {
          dispatch({ type: "STREAM_ERROR", payload: errPayload });
        },
        onComplete: () => {
          dispatch({ type: "STREAM_COMPLETE" });
        },
      });
    },
    []
  );

  const runCounterfactualReVote = useCallback(
    async (nextRemoved, nextReinstated) => {
      const cur = stateRef.current;
      if (nextRemoved.length === 0 && nextReinstated.length === 0) {
        dispatch({ type: "RESET_COUNTERFACTUALS" });
        return;
      }

      const prevRemoved = cur.removedExhibitIds;
      const prevReinstated = cur.reinstatedExhibitIds;
      const token = sessionTokenRef.current;

      dispatch({
        type: "REVOTE_START",
        payload: {
          removedExhibitIds: nextRemoved,
          reinstatedExhibitIds: nextReinstated,
        },
      });

      try {
        const resp = await postReVote({
          trial_id: cur.trialId || "tr_stateless_client",
          removed_exhibit_ids: nextRemoved,
          reinstated_exhibit_ids: nextReinstated,
          claim_fallback: cur.inputText || null,
          exhibits_fallback: cur.exhibits,
          credibility_fallback: cur.originalCredibility || cur.credibility,
          original_verdict_fallback:
            cur.originalRuling?.final_verdict ||
            cur.ruling?.final_verdict ||
            null,
        });
        if (sessionTokenRef.current !== token) return;
        dispatch({ type: "REVOTE_SUCCESS", payload: resp });
      } catch (err) {
        if (sessionTokenRef.current !== token) return;
        dispatch({
          type: "REVOTE_ERROR",
          payload: {
            prevRemoved,
            prevReinstated,
            message: err?.message || "Counterfactual re-vote request failed.",
          },
        });
      }
    },
    []
  );

  const togglePullExhibit = useCallback(
    async (exhibitId) => {
      const cur = stateRef.current;
      if (cur.status !== "complete" || cur.isReVoting || !cur.ruling) return;
      const target = cur.exhibits.find((e) => e.exhibit_id === exhibitId);
      if (!target || !target.is_admitted) return;

      const nextRemoved = toggleIdInList(cur.removedExhibitIds, exhibitId);
      await runCounterfactualReVote(nextRemoved, cur.reinstatedExhibitIds);
    },
    [runCounterfactualReVote]
  );

  const toggleReinstateExhibit = useCallback(
    async (exhibitId) => {
      const cur = stateRef.current;
      if (cur.status !== "complete" || cur.isReVoting || !cur.ruling) return;
      const target = cur.exhibits.find((e) => e.exhibit_id === exhibitId);
      const tier = target?.bailiff?.tier;
      if (!target || !REINSTATABLE_PERJURY_TIERS.has(tier)) return;

      const nextReinstated = toggleIdInList(cur.reinstatedExhibitIds, exhibitId);
      await runCounterfactualReVote(cur.removedExhibitIds, nextReinstated);
    },
    [runCounterfactualReVote]
  );

  const resetCounterfactuals = useCallback(() => {
    const cur = stateRef.current;
    if (cur.isReVoting) return;
    dispatch({ type: "RESET_COUNTERFACTUALS" });
  }, []);

  const runStressTest = useCallback(async () => {
    const cur = stateRef.current;
    if (
      cur.status !== "complete" ||
      cur.isStressTesting ||
      cur.isReVoting ||
      !cur.ruling
    ) {
      return;
    }

    const token = sessionTokenRef.current;
    dispatch({ type: "STRESS_TEST_START" });

    try {
      const resp = await postStressTest({
        trial_id: cur.trialId || "tr_stateless_client",
        max_exhibits_to_test: 4,
        claim_fallback: cur.inputText || null,
        exhibits_fallback: cur.exhibits,
        credibility_fallback: cur.originalCredibility || cur.credibility,
        original_verdict_fallback:
          cur.originalRuling?.final_verdict ||
          cur.ruling?.final_verdict ||
          null,
      });
      if (sessionTokenRef.current !== token) return;
      dispatch({ type: "STRESS_TEST_SUCCESS", payload: resp });
    } catch (err) {
      if (sessionTokenRef.current !== token) return;
      dispatch({
        type: "STRESS_TEST_ERROR",
        payload: err?.message || "Fragility stress test failed.",
      });
    }
  }, []);

  const cancelTrial = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    sessionTokenRef.current += 1;
    dispatch({ type: "CANCEL_STREAM" });
  }, []);

  const resetTrial = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    sessionTokenRef.current += 1;
    dispatch({ type: "RESET_TRIAL" });
  }, []);

  const dismissObjectionBanner = useCallback(() => {
    dispatch({ type: "DISMISS_OBJECTION_BANNER" });
  }, []);

  const openDiffDrawer = useCallback((exhibit) => {
    dispatch({ type: "OPEN_DIFF_DRAWER", payload: exhibit });
  }, []);

  const closeDiffDrawer = useCallback(() => {
    dispatch({ type: "CLOSE_DIFF_DRAWER" });
  }, []);

  return {
    state,
    dispatch,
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
  };
}
