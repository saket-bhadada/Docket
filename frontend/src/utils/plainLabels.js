/**
 * Plain-English labels and semantic color tokens for PERJURY's minimalist UI.
 * Translates internal backend enums into effortless, 3-second human language.
 */

export const INSTANT_CASE_PLAIN_TITLES = {
  case_1_coffee_context: {
    label: "Coffee & Mortality (Cropped Context Trap)",
    tag: "Cropped Context Trap",
  },
  case_2_great_wall: {
    label: "Great Wall from Moon (False Myth)",
    tag: "False Myth",
  },
  case_3_chatbot_audit: {
    label: "NASA Webb Chatbot Audit (Hallucinated Answer)",
    tag: "Hallucinated AI Answer",
  },
};

export function formatInstantCaseLabel(caseMeta) {
  if (!caseMeta) return { label: "Instant Demo Case", tag: "Demo" };
  const mapped = INSTANT_CASE_PLAIN_TITLES[caseMeta.case_id];
  if (mapped) return mapped;
  return {
    label: caseMeta.title || "Instant Demo Case",
    tag:
      caseMeta.highlight_badge ||
      (caseMeta.mode === "chatbot_audit" ? "AI Answer Audit" : "Claim Check"),
  };
}

/**
 * Map internal BailiffStatus enum to plain-English UI labels (View 1 Evidence cards).
 */
export function getPlainBailiffMeta(tier, fuzzyScore = 0) {
  const roundedMatch = Math.round(Number(fuzzyScore || 0));

  switch (tier) {
    case "ADMITTED":
      return {
        label: "Verified Quote",
        agentDecision: "Admitted — Verified Quote",
        matchText: `${roundedMatch}% exact text match`,
        dotCls: "bg-emerald-400",
        pillCls:
          "border border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
        cardBorderCls: "border-white/[0.08]",
        strokeColor: "#10b981",
        dash: "none",
        isPerjury: false,
        isContextCut: false,
      };

    case "PERJURY_CONTEXT_AMPUTATION":
      return {
        label: "Caught: Missing Context (-20%)",
        agentDecision: "Struck: Cropped Important Context (-20%)",
        matchText: `${roundedMatch}% text match · key caveat cut out`,
        dotCls: "bg-red-500",
        pillCls: "border border-red-500/40 bg-red-500/15 text-red-200",
        cardBorderCls: "border-red-500/30",
        strokeColor: "#ef4444",
        dash: "3 4",
        isPerjury: true,
        isContextCut: true,
      };

    case "PERJURY_FABRICATED":
      return {
        label: "Caught: Fake Quote (-25%)",
        agentDecision: "Struck: Fabricated Quote (-25%)",
        matchText:
          roundedMatch > 0
            ? `Only ${roundedMatch}% match in source (fake or altered quote)`
            : "Quote not found in cited source",
        dotCls: "bg-red-500",
        pillCls: "border border-red-500/40 bg-red-500/15 text-red-200",
        cardBorderCls: "border-red-500/30",
        strokeColor: "#ef4444",
        dash: "3 4",
        isPerjury: true,
        isContextCut: false,
      };

    case "PERJURY_OVERREACH":
    case "CONTESTED":
      return {
        label: "Warning: Exaggerated Claim (-10%)",
        agentDecision: "Downgraded: Overclaimed Beyond Text (-10%)",
        matchText: `${roundedMatch}% exact text match · conclusion stretches quote`,
        dotCls: "bg-amber-400",
        pillCls: "border border-amber-500/35 bg-amber-500/10 text-amber-200",
        cardBorderCls: "border-amber-500/25",
        strokeColor: "#f59e0b",
        dash: "5 4",
        isPerjury: true,
        isContextCut: false,
      };

    case "INADMISSIBLE_UNREACHABLE":
    default:
      return {
        label: "Source Blocked / Paywalled (No Penalty)",
        agentDecision: "Skipped: Paywalled or Unreachable (0% penalty)",
        matchText: "Page blocked scraping · neither side penalized",
        dotCls: "bg-zinc-500",
        pillCls: "border border-white/10 bg-white/[0.04] text-zinc-400",
        cardBorderCls: "border-white/[0.06]",
        strokeColor: "#71717a",
        dash: "2 5",
        isPerjury: false,
        isContextCut: false,
      };
  }
}

/**
 * Plain-English verdict headline & consensus pill for View 1 Verdict Card.
 */
export function getPlainVerdictMeta(ruling) {
  if (!ruling) {
    return {
      headline: "TRIAL IN PROGRESS",
      shortVerdict: "PENDING",
      consensusText: "Live Trial",
      tone: "neutral",
      headlineCls: "text-white",
      pillCls: "border-white/15 bg-white/[0.05] text-zinc-300",
      cardBorderCls: "border-white/[0.08]",
    };
  }

  const finalVerdict = ruling.final_verdict;
  const consensus = ruling.consensus;

  let consensusText = "3–0 Unanimous";
  if (consensus === "SPLIT") {
    consensusText = "2–1 Split (See Dissent)";
  } else if (consensus === "HUNG_JURY" || finalVerdict === "HUNG_JURY") {
    consensusText = "Hung Jury (Low Confidence)";
  }

  if (consensus === "HUNG_JURY" || finalVerdict === "HUNG_JURY" || finalVerdict === "UNVERIFIABLE") {
    return {
      headline: "HUNG JURY — MODELS DISAGREE",
      shortVerdict: "HUNG JURY",
      consensusText,
      tone: "amber",
      headlineCls: "text-amber-300",
      pillCls: "border-amber-500/35 bg-amber-500/12 text-amber-200",
      cardBorderCls: "border-amber-500/30",
    };
  }

  if (finalVerdict === "SUPPORTED") {
    return {
      headline: "SUPPORTED BY EVIDENCE",
      shortVerdict: "SUPPORTED",
      consensusText,
      tone: "emerald",
      headlineCls: "text-emerald-300",
      pillCls:
        consensus === "SPLIT"
          ? "border-amber-500/35 bg-amber-500/12 text-amber-200"
          : "border-emerald-500/35 bg-emerald-500/12 text-emerald-200",
      cardBorderCls: "border-emerald-500/30",
    };
  }

  return {
    headline: "REFUTED BY EVIDENCE",
    shortVerdict: "REFUTED",
    consensusText,
    tone: "crimson",
    headlineCls: "text-red-300",
    pillCls:
      consensus === "SPLIT"
        ? "border-amber-500/35 bg-amber-500/12 text-amber-200"
        : "border-red-500/35 bg-red-500/12 text-red-200",
    cardBorderCls: "border-red-500/30",
  };
}

/**
 * Plain-English 4-step progress mapping from internal activePhase.
 */
export const PLAIN_PROGRESS_STEPS = [
  { num: 1, key: "sources", label: "Finding Sources" },
  { num: 2, key: "lawyers", label: "Lawyers Arguing" },
  { num: 3, key: "factcheck", label: "Fact-Checking Quotes" },
  { num: 4, key: "vote", label: "3-AI Blind Vote" },
];

export function getPlainProgressState(activePhase, status, state = {}) {
  if (status === "complete" || activePhase === "complete") {
    return {
      activeStep: 5, // all 4 done
      sentence: "Verdict delivered by 3 independent blind AI models.",
    };
  }

  switch (activePhase) {
    case "discovery":
      return {
        activeStep: 1,
        sentence:
          state.sources?.length > 0
            ? `Found ${state.sources.length} live web sources — handing texts to both AI lawyers...`
            : "Searching live web sources and reading full article text...",
      };
    case "opening":
      return {
        activeStep: 2,
        sentence:
          "Prosecution and Defence AI lawyers are writing opening arguments with verbatim quotes...",
      };
    case "cross_exam":
      return {
        activeStep: 2,
        sentence:
          "Cross-examination: both AI lawyers are challenging surviving quotes and opponent lies...",
      };
    case "bailiff":
      return {
        activeStep: 3,
        sentence:
          "Fact-checking every lawyer quote word-for-word and scanning ±500 characters for cropped context...",
      };
    case "deliberation": {
      const voted = state.jurorVotes?.length || 0;
      return {
        activeStep: 4,
        sentence: `Blind 3-model jury voting on verified quotes only (${voted} of 3 AI models voted)...`,
      };
    }
    default:
      return {
        activeStep: 1,
        sentence: state.phaseMessage || "Starting courtroom trial...",
      };
  }
}

export function formatSourceStatusPlain(fetchStatus) {
  switch (fetchStatus) {
    case "ok":
      return { label: "Readable", cls: "text-emerald-300 border-emerald-500/25 bg-emerald-500/10" };
    case "paywalled":
      return { label: "Paywalled", cls: "text-zinc-400 border-white/10 bg-white/[0.04]" };
    case "timeout":
      return { label: "Timed Out", cls: "text-zinc-400 border-white/10 bg-white/[0.04]" };
    case "unreachable":
    default:
      return { label: "Unreachable", cls: "text-zinc-400 border-white/10 bg-white/[0.04]" };
  }
}
