import { useCallback, useEffect, useReducer, useRef } from "react";
import { streamTrial } from "../api/client.js";

const PERJURY_BANNER_TIERS = new Set([
  "PERJURY_FABRICATED",
  "PERJURY_CONTEXT_AMPUTATION",
  "PERJURY_OVERREACH",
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
  // Phase 6 ready slots (zero-refactor extension points):
  exhibitBadges: {},
  counterfactualResult: null,
  stressTestResult: null,
};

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
          return {
            ...state,
            trialId: nextTrialId,
            status: "complete",
            activePhase: "complete",
            phaseMessage: "Verdict locked and entered into the record.",
            ruling,
            jurorVotes: votes,
            meterScore:
              typeof ruling?.final_meter_score === "number"
                ? ruling.final_meter_score
                : state.meterScore,
            credibility: data.credibility
              ? { ...state.credibility, ...data.credibility }
              : state.credibility,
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

    case "APPLY_PHASE6_PATCH":
      // Extension action reserved for Phase 6 counterfactual re-vote & stress-test overlays
      return {
        ...state,
        ...action.payload,
      };

    default:
      return state;
  }
}

export function useTrialStream() {
  const [state, dispatch] = useReducer(trialReducer, INITIAL_TRIAL_STATE);
  const abortRef = useRef(null);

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

  const cancelTrial = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    dispatch({ type: "CANCEL_STREAM" });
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
    dismissObjectionBanner,
    openDiffDrawer,
    closeDiffDrawer,
  };
}
