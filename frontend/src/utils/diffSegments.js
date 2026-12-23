/**
 * Bulletproof ±500-character forensic ContextDiff segmenter.
 *
 * Splits `window_text` into ordered, non-overlapping spans:
 *   `Array<{ text: string, type: "normal" | "quote" | "omitted" }>`
 *
 * Rules:
 * - Clamps all indices safely within `[0, window_text.length]`.
 * - Handles `omitted` before `quote`, after `quote`, or overlapping (`"omitted"` takes red priority).
 * - Handles `omitted_start == null` or `omitted_end == null` cleanly by highlighting only the quote.
 */

function clampIndex(value, maxLen) {
  const num = Number(value);
  if (!Number.isFinite(num)) return 0;
  return Math.max(0, Math.min(maxLen, Math.trunc(num)));
}

/**
 * @param {object | null | undefined} contextDiff
 * @returns {Array<{ text: string, type: "normal" | "quote" | "omitted" }>}
 */
export function buildDiffSegments(contextDiff) {
  if (!contextDiff || typeof contextDiff.window_text !== "string") {
    return [];
  }

  const text = contextDiff.window_text;
  const len = text.length;
  if (len === 0) {
    return [];
  }

  const hasQuoteBounds =
    contextDiff.quote_start !== null &&
    contextDiff.quote_start !== undefined &&
    contextDiff.quote_end !== null &&
    contextDiff.quote_end !== undefined;

  const qStart = hasQuoteBounds ? clampIndex(contextDiff.quote_start, len) : 0;
  const qEnd = hasQuoteBounds ? clampIndex(contextDiff.quote_end, len) : 0;
  const validQuote = hasQuoteBounds && qEnd > qStart;

  const hasOmittedBounds =
    contextDiff.omitted_start !== null &&
    contextDiff.omitted_start !== undefined &&
    contextDiff.omitted_end !== null &&
    contextDiff.omitted_end !== undefined;

  const oStart = hasOmittedBounds ? clampIndex(contextDiff.omitted_start, len) : 0;
  const oEnd = hasOmittedBounds ? clampIndex(contextDiff.omitted_end, len) : 0;
  const validOmitted = hasOmittedBounds && oEnd > oStart;

  const cutSet = new Set([0, len]);
  if (validQuote) {
    cutSet.add(qStart);
    cutSet.add(qEnd);
  }
  if (validOmitted) {
    cutSet.add(oStart);
    cutSet.add(oEnd);
  }

  const cuts = Array.from(cutSet).sort((a, b) => a - b);
  const segments = [];

  for (let i = 0; i < cuts.length - 1; i += 1) {
    const start = cuts[i];
    const end = cuts[i + 1];
    if (end <= start) continue;

    let segType = "normal";
    if (validOmitted && start >= oStart && end <= oEnd) {
      // Red priority if omitted span overlaps quote span
      segType = "omitted";
    } else if (validQuote && start >= qStart && end <= qEnd) {
      segType = "quote";
    }

    const sliceText = text.slice(start, end);
    if (!sliceText) continue;

    const prev = segments[segments.length - 1];
    if (prev && prev.type === segType) {
      prev.text += sliceText;
    } else {
      segments.push({ text: sliceText, type: segType });
    }
  }

  return segments;
}
