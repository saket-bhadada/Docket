/**
 * Verification Gate 5 — Deterministic Node ESM tests for:
 *  1. `parseSSEChunk` across split multi-chunk SSE frames (`\n\n` & `\r\n\r\n`)
 *  2. `buildDiffSegments` for omitted-after-quote, omitted-before-quote,
 *     overlapping spans (red priority), out-of-bounds clamping, and null `omitted_start`
 *  3. Real backend cached case ContextDiff compatibility (`case_1` & `case_3`)
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { parseSSEChunk } from "../src/api/client.js";
import { buildDiffSegments } from "../src/utils/diffSegments.js";
import {
  INITIAL_TRIAL_STATE,
  mergeDiscoveredBadges,
  toggleIdInList,
  trialReducer,
} from "../src/hooks/useTrialStream.js";
import { buildAgentTranscript } from "../src/utils/agentTranscript.js";
import {
  getPlainBailiffMeta,
  getPlainVerdictMeta,
} from "../src/utils/plainLabels.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

function pass(label) {
  console.log(`[PASS] ${label}`);
}

// ---------------------------------------------------------------------------
// 1. parseSSEChunk tests (\n\n, \r\n\r\n, and mid-frame / mid-CRLF splits)
// ---------------------------------------------------------------------------
{
  const wireStream =
    'event: trial_started\ndata: {"event":"trial_started","trial_id":"tr_01","data":{"meter_score":50}}\n\n' +
    ": heartbeat comment\r\n\r\n" +
    'event: objection_strike\r\ndata: {"event":"objection_strike","trial_id":"tr_01","data":{"penalty":-20}}\r\n\r\n' +
    'event: verdict_reached\ndata: {"event":"verdict_reached","trial_id":"tr_01","data":{"verdict":"REFUTED"}}\n\n';

  // Feed in arbitrarily sliced chunks (including splitting right between \r and \n\r\n!)
  const chunkSizes = [11, 29, 44, 17, 3, 1, 38, 52, 999];
  let cursor = 0;
  let buffer = "";
  const collected = [];

  for (const size of chunkSizes) {
    if (cursor >= wireStream.length) break;
    const chunk = wireStream.slice(cursor, cursor + size);
    cursor += size;
    buffer += chunk;
    const { events, remainder } = parseSSEChunk(buffer);
    buffer = remainder;
    collected.push(...events);
  }

  assert.equal(buffer, "", "Remainder buffer should be empty after final frame boundary");
  assert.equal(collected.length, 3, "Expected exactly 3 parsed SSE events (heartbeat skipped)");
  assert.deepEqual(
    collected.map((e) => e.event),
    ["trial_started", "objection_strike", "verdict_reached"]
  );
  assert.equal(JSON.parse(collected[1].data).data.penalty, -20);
  pass("parseSSEChunk handles split multi-chunk \\n\\n and \\r\\n\\r\\n frames cleanly");
}

// ---------------------------------------------------------------------------
// 2. buildDiffSegments tests
// ---------------------------------------------------------------------------
{
  // 2A. Omitted AFTER quote
  const textAfter = "Intro. Coffee lowered mortality by 12%. However, observational data cannot prove causation. End.";
  const q1 = "Coffee lowered mortality by 12%.";
  const o1 = "However, observational data cannot prove causation.";
  const segsAfter = buildDiffSegments({
    window_text: textAfter,
    quote_start: textAfter.indexOf(q1),
    quote_end: textAfter.indexOf(q1) + q1.length,
    omitted_sentence: o1,
    omitted_start: textAfter.indexOf(o1),
    omitted_end: textAfter.indexOf(o1) + o1.length,
  });
  assert.equal(segsAfter.map((s) => s.text).join(""), textAfter);
  assert.deepEqual(
    segsAfter.map((s) => s.type),
    ["normal", "quote", "normal", "omitted", "normal"]
  );
  assert.equal(segsAfter[1].text, q1);
  assert.equal(segsAfter[3].text, o1);
  pass("buildDiffSegments handles omitted_start AFTER quote_end");

  // 2B. Omitted BEFORE quote
  const textBefore = "Note: Tested only in mice at 50x human dose. Compound-X reduced fat mass by 42%. Tail.";
  const o2 = "Note: Tested only in mice at 50x human dose.";
  const q2 = "Compound-X reduced fat mass by 42%.";
  const segsBefore = buildDiffSegments({
    window_text: textBefore,
    quote_start: textBefore.indexOf(q2),
    quote_end: textBefore.indexOf(q2) + q2.length,
    omitted_sentence: o2,
    omitted_start: textBefore.indexOf(o2),
    omitted_end: textBefore.indexOf(o2) + o2.length,
  });
  assert.equal(segsBefore.map((s) => s.text).join(""), textBefore);
  assert.deepEqual(
    segsBefore.map((s) => s.type),
    ["omitted", "normal", "quote", "normal"]
  );
  assert.equal(segsBefore[0].text, o2);
  assert.equal(segsBefore[2].text, q2);
  pass("buildDiffSegments handles omitted_start BEFORE quote_start");

  // 2C. Partially overlapping spans ("omitted" gets red priority on overlap)
  const textOverlap = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  // quote: [4, 20), omitted: [12, 28) -> [0,4) normal, [4,12) quote, [12,28) omitted, [28,36) normal
  const segsOverlap = buildDiffSegments({
    window_text: textOverlap,
    quote_start: 4,
    quote_end: 20,
    omitted_sentence: textOverlap.slice(12, 28),
    omitted_start: 12,
    omitted_end: 28,
  });
  assert.equal(segsOverlap.map((s) => s.text).join(""), textOverlap);
  assert.deepEqual(segsOverlap, [
    { text: "0123", type: "normal" },
    { text: "456789AB", type: "quote" },
    { text: "CDEFGHIJKLMNOPQR", type: "omitted" },
    { text: "STUVWXYZ", type: "normal" },
  ]);
  pass("buildDiffSegments gives 'omitted' red priority on overlapping spans");

  // 2D. Null omitted_start / omitted_end + out-of-bounds index clamping
  const textNull = "Prefix. Verified quote text here. Suffix.";
  const qNull = "Verified quote text here.";
  const segsNull = buildDiffSegments({
    window_text: textNull,
    quote_start: textNull.indexOf(qNull),
    quote_end: textNull.indexOf(qNull) + qNull.length,
    omitted_sentence: "External caveat sentence",
    omitted_start: null,
    omitted_end: null,
  });
  assert.equal(segsNull.map((s) => s.text).join(""), textNull);
  assert.deepEqual(
    segsNull.map((s) => s.type),
    ["normal", "quote", "normal"]
  );
  assert.equal(segsNull[1].text, qNull);

  const clamped = buildDiffSegments({
    window_text: "Short window",
    quote_start: -50,
    quote_end: 999,
    omitted_sentence: "",
    omitted_start: null,
    omitted_end: null,
  });
  assert.deepEqual(clamped, [{ text: "Short window", type: "quote" }]);
  pass("buildDiffSegments handles null omitted_start and clamps out-of-bounds indices");
}

// ---------------------------------------------------------------------------
// 3. Cross-check against real backend cached_cases JSON files (read-only)
// ---------------------------------------------------------------------------
{
  const cacheDir = path.resolve(__dirname, "../../backend/data/cached_cases");
  for (const filename of ["case_1_coffee_context.json", "case_3_chatbot_audit.json"]) {
    const raw = JSON.parse(fs.readFileSync(path.join(cacheDir, filename), "utf-8"));
    const amputations = raw.stored_trial.exhibits.filter(
      (e) => e.bailiff?.tier === "PERJURY_CONTEXT_AMPUTATION"
    );
    assert.ok(amputations.length >= 1, `${filename} has at least 1 context amputation exhibit`);
    for (const ex of amputations) {
      const segs = buildDiffSegments(ex.bailiff.context_diff);
      assert.equal(
        segs.map((s) => s.text).join(""),
        ex.bailiff.context_diff.window_text,
        `Reconstructed window_text exact match on ${filename} (${ex.exhibit_id})`
      );
      assert.ok(
        segs.some((s) => s.type === "omitted"),
        `Omitted segment highlighted on ${filename} (${ex.exhibit_id})`
      );
    }
  }
  pass("buildDiffSegments verified against live backend case_1 and case_3 ContextDiff records");
}

// ---------------------------------------------------------------------------
// 4. Phase 6 Counterfactual Reducer, Badge Accumulation & Reset Logic
// ---------------------------------------------------------------------------
{
  assert.deepEqual(toggleIdInList(["P-1", "D-1"], "P-1"), ["D-1"]);
  assert.deepEqual(toggleIdInList(["D-1"], "P-2"), ["D-1", "P-2"]);

  // Simulate verdict_reached locking originalRuling & originalMeterScore
  const originalRuling = {
    consensus: "UNANIMOUS",
    final_verdict: "REFUTED",
    avg_confidence: 0.86,
    final_meter_score: 12.5,
    votes: [
      { juror_id: "juror_1", verdict: "REFUTED", confidence: 0.9, one_line_reasoning: "Refuted." },
      { juror_id: "juror_2", verdict: "REFUTED", confidence: 0.85, one_line_reasoning: "Refuted." },
      { juror_id: "juror_3", verdict: "REFUTED", confidence: 0.83, one_line_reasoning: "Refuted." },
    ],
  };

  let st = trialReducer(INITIAL_TRIAL_STATE, {
    type: "SSE_EVENT",
    payload: {
      event: "verdict_reached",
      trial_id: "tr_phase6",
      data: {
        ruling: originalRuling,
        credibility: { prosecution: 100, defence: 75, prosecution_strikes: 0, defence_strikes: 1 },
        total_duration_ms: 19400,
      },
    },
  });

  assert.equal(st.status, "complete");
  assert.equal(st.originalMeterScore, 12.5);
  assert.equal(st.originalRuling.final_verdict, "REFUTED");

  // Simulate pulling P-1 flipping verdict REFUTED -> SUPPORTED and awarding KEYSTONE_EVIDENCE
  st = trialReducer(st, {
    type: "REVOTE_START",
    payload: { removedExhibitIds: ["P-1"], reinstatedExhibitIds: [] },
  });
  assert.equal(st.isReVoting, true);

  st = trialReducer(st, {
    type: "REVOTE_SUCCESS",
    payload: {
      trial_id: "tr_phase6",
      original_verdict: "REFUTED",
      verdict_flipped: true,
      meter_shift: 75.5,
      badges_awarded: { "P-1": "KEYSTONE_EVIDENCE" },
      new_ruling: {
        consensus: "SPLIT",
        final_verdict: "SUPPORTED",
        avg_confidence: 0.76,
        final_meter_score: 88.0,
        votes: [
          { juror_id: "juror_1", verdict: "SUPPORTED", confidence: 0.8, one_line_reasoning: "Supported." },
        ],
      },
    },
  });

  assert.equal(st.isReVoting, false);
  assert.equal(st.ruling.final_verdict, "SUPPORTED");
  assert.equal(st.meterScore, 88.0);
  assert.equal(st.originalMeterScore, 12.5);
  assert.deepEqual(st.exhibitBadges, { "P-1": "KEYSTONE_EVIDENCE" });

  // Stress test merges VERDICT_SAVING_OBJECTION without losing P-1 KEYSTONE_EVIDENCE
  st = trialReducer(st, {
    type: "STRESS_TEST_SUCCESS",
    payload: {
      trial_id: "tr_phase6",
      classification: "FRAGILE — Single Point of Failure",
      keystone_exhibit_ids: ["P-1"],
      verdict_saving_objection_ids: ["D-2"],
      results: [],
    },
  });
  assert.deepEqual(st.exhibitBadges, {
    "P-1": "KEYSTONE_EVIDENCE",
    "D-2": "VERDICT_SAVING_OBJECTION",
  });

  // Resetting counterfactuals snaps ruling & meter back to original while preserving discovered badges
  st = trialReducer(st, { type: "RESET_COUNTERFACTUALS" });
  assert.equal(st.ruling.final_verdict, "REFUTED");
  assert.equal(st.meterScore, 12.5);
  assert.equal(st.reVoteResult, null);
  assert.deepEqual(st.removedExhibitIds, []);
  assert.deepEqual(st.exhibitBadges, {
    "P-1": "KEYSTONE_EVIDENCE",
    "D-2": "VERDICT_SAVING_OBJECTION",
  });

  assert.deepEqual(
    mergeDiscoveredBadges(
      { "P-1": "KEYSTONE_EVIDENCE" },
      { reVoteResponse: { badges_awarded: { "D-3": "VERDICT_SAVING_OBJECTION" } } }
    ),
    { "P-1": "KEYSTONE_EVIDENCE", "D-3": "VERDICT_SAVING_OBJECTION" }
  );

  pass("Phase 6 counterfactual reducer, meter lock snapshot, badge accumulation & reset verified");
}

// ---------------------------------------------------------------------------
// 5. Agent Room Transcript Synthesizer & Plain-English Labels against Cached Cases
// ---------------------------------------------------------------------------
{
  const cacheDir = path.resolve(__dirname, "../../backend/data/cached_cases");
  for (const filename of [
    "case_1_coffee_context.json",
    "case_2_great_wall.json",
    "case_3_chatbot_audit.json",
  ]) {
    const raw = JSON.parse(fs.readFileSync(path.join(cacheDir, filename), "utf-8"));
    let st = { ...INITIAL_TRIAL_STATE };
    for (const evt of raw.events) {
      st = trialReducer(st, { type: "SSE_EVENT", payload: evt });
    }
    const { entries, counts } = buildAgentTranscript(st);
    assert.ok(counts.discovery === 1, `${filename}: Discovery Agent card synthesized`);
    assert.ok(counts.prosecution >= 1, `${filename}: Prosecution AI cards synthesized`);
    assert.ok(counts.defence >= 1, `${filename}: Defence AI cards synthesized`);
    assert.equal(counts.bailiff, st.exhibits.length, `${filename}: 1 Bailiff reply per exhibit`);
    assert.equal(counts.jury, 3, `${filename}: 3 Blind Juror cards synthesized`);
    assert.equal(counts.all, entries.length);

    const vMeta = getPlainVerdictMeta(st.ruling);
    assert.ok(
      ["SUPPORTED BY EVIDENCE", "REFUTED BY EVIDENCE", "HUNG JURY — MODELS DISAGREE"].includes(
        vMeta.headline
      )
    );
  }
  assert.equal(
    getPlainBailiffMeta("PERJURY_CONTEXT_AMPUTATION", 94).label,
    "Caught: Missing Context (-20%)"
  );
  assert.equal(
    getPlainBailiffMeta("PERJURY_FABRICATED", 18).label,
    "Caught: Fake Quote (-25%)"
  );
  pass("Agent Room transcript synthesizer & plain-English labels verified across all 3 cached cases");
}

console.log("\nALL PHASE 5 & PHASE 6 VERIFICATION CHECKS PASSED.");
