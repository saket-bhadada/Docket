/**
 * Synthesizes a clean, ordered chronological courtroom transcript directly from
 * `useTrialStream` state (`sources`, `briefs`, `exhibits`, `jurorVotes`, `ruling`)
 * with zero backend changes required.
 */

export const AGENT_FILTERS = [
  {
    id: "all",
    label: "All Activity",
    subtitle: "Chronological feed",
    avatarRole: "hero",
  },
  {
    id: "discovery",
    label: "Discovery Agent",
    subtitle: "Gathered web sources",
    avatarRole: "discovery",
  },
  {
    id: "prosecution",
    label: "Prosecution AI",
    subtitle: "Argues claim is FALSE",
    avatarRole: "prosecution",
  },
  {
    id: "defence",
    label: "Defence AI",
    subtitle: "Argues claim is TRUE",
    avatarRole: "defence",
  },
  {
    id: "bailiff",
    label: "Bailiff Checker",
    subtitle: "Code + Context Verifier",
    avatarRole: "bailiff",
  },
  {
    id: "jury",
    label: "3-Model Jury",
    subtitle: "Blind Independent Judges",
    avatarRole: "jury",
  },
];

const SEAT_LABELS = {
  juror_1: "Juror 1",
  juror_2: "Juror 2",
  juror_3: "Juror 3",
};

/**
 * Build chronological agent activity entries + per-agent badge counts.
 *
 * @param {object} trialState - State from `useTrialStream()`
 * @returns {{ entries: Array<object>, counts: Record<string, number> }}
 */
export function buildAgentTranscript(trialState = {}) {
  const sources = Array.isArray(trialState.sources) ? trialState.sources : [];
  const briefs = trialState.briefs || { prosecution: [], defence: [] };
  const exhibits = Array.isArray(trialState.exhibits) ? trialState.exhibits : [];
  const jurorVotes = Array.isArray(trialState.jurorVotes)
    ? trialState.jurorVotes
    : [];
  const ruling = trialState.ruling || null;

  const entries = [];

  // 1. Discovery Agent Card
  if (sources.length > 0) {
    entries.push({
      id: "discovery-docket",
      agent: "discovery",
      avatarRole: "discovery",
      agentName: "Discovery Agent",
      roleSubtitle: "Web Source Gatherer",
      stageTag: "1 · Source Discovery",
      sources,
      totalChars: trialState.totalSourceChars || 0,
    });
  }

  // Helper to append a round ("opening" then "cross_exam"):
  //   - Prosecution brief + submitted exhibits
  //   - Defence brief + submitted exhibits
  //   - Interleaved Bailiff Checker reply card immediately after each submitted exhibit
  const appendRound = (roundKey, stageBriefLabel, stageBailiffLabel) => {
    const prosBrief = (briefs.prosecution || []).find(
      (b) => b.round === roundKey
    );
    const defBrief = (briefs.defence || []).find((b) => b.round === roundKey);
    const roundExhibits = exhibits.filter(
      (e) => (e.round || "opening") === roundKey
    );

    const prosExhibits = roundExhibits.filter((e) => e.side === "prosecution");
    const defExhibits = roundExhibits.filter((e) => e.side === "defence");

    // Emit Prosecution brief card + immediate Bailiff reply for each Prosecution exhibit
    if (prosBrief || prosExhibits.length > 0) {
      entries.push({
        id: `prosecution-${roundKey}`,
        agent: "prosecution",
        avatarRole: "prosecution",
        agentName: "Prosecution AI",
        roleSubtitle: "Arguing Claim Is False / Unsupported",
        stageTag: stageBriefLabel,
        round: roundKey,
        thesis: prosBrief?.thesis || "",
        expectedExhibitCount: prosBrief?.exhibit_count ?? prosExhibits.length,
        exhibits: prosExhibits,
      });

      for (const ex of prosExhibits) {
        entries.push({
          id: `bailiff-${ex.exhibit_id}`,
          agent: "bailiff",
          avatarRole: "bailiff",
          agentName: "Bailiff Checker",
          roleSubtitle: "Deterministic Quote + ±500-Char Context Verifier",
          stageTag: stageBailiffLabel,
          targetSide: "Prosecution AI",
          exhibit: ex,
        });
      }
    }

    // Emit Defence brief card + immediate Bailiff reply for each Defence exhibit
    if (defBrief || defExhibits.length > 0) {
      entries.push({
        id: `defence-${roundKey}`,
        agent: "defence",
        avatarRole: "defence",
        agentName: "Defence AI",
        roleSubtitle: "Arguing Claim Is True / Supported",
        stageTag: stageBriefLabel,
        round: roundKey,
        thesis: defBrief?.thesis || "",
        expectedExhibitCount: defBrief?.exhibit_count ?? defExhibits.length,
        exhibits: defExhibits,
      });

      for (const ex of defExhibits) {
        entries.push({
          id: `bailiff-${ex.exhibit_id}`,
          agent: "bailiff",
          avatarRole: "bailiff",
          agentName: "Bailiff Checker",
          roleSubtitle: "Deterministic Quote + ±500-Char Context Verifier",
          stageTag: stageBailiffLabel,
          targetSide: "Defence AI",
          exhibit: ex,
        });
      }
    }
  };

  appendRound("opening", "Opening Brief", "Bailiff Fact-Check");
  appendRound("cross_exam", "Cross-Examination", "Bailiff Rebuttal Check");

  // 4. Blind 3-Model Jury Individual Votes
  const orderedVotes = [...jurorVotes].sort((a, b) =>
    String(a.juror_id || "").localeCompare(String(b.juror_id || ""))
  );

  for (const vote of orderedVotes) {
    const seatTitle = SEAT_LABELS[vote.juror_id] || vote.juror_id;
    entries.push({
      id: `jury-${vote.juror_id}`,
      agent: "jury",
      avatarRole: "jury",
      agentName: `${seatTitle} (${vote.model_family || "Independent Model"})`,
      roleSubtitle: "Blind Independent Judge · Sees Only Verified Quotes",
      stageTag: "Blind Vote",
      vote,
      isDissenter:
        ruling?.consensus === "SPLIT" &&
        ruling?.dissenting_vote?.juror_id === vote.juror_id,
    });
  }

  const counts = {
    all: entries.length,
    discovery: 0,
    prosecution: 0,
    defence: 0,
    bailiff: 0,
    jury: 0,
  };
  for (const item of entries) {
    if (counts[item.agent] !== undefined) {
      counts[item.agent] += 1;
    }
  }

  return { entries, counts };
}
