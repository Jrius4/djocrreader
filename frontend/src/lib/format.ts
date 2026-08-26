import type { MatchQuality, ScanStatus } from "./types";

export type Tone = "green" | "yellow" | "red" | "gray" | "blue";

/**
 * Bands used for both the per-field OCR confidence and the overall read
 * quality. They differ in meaning: a field's number is how sure the OCR was
 * of those characters, while the overall number also folds in how many fields
 * were found and whether they were read from a label or guessed by regex.
 * See overall_confidence() in backend/scans/ocr/merge.py.
 */
export function confidenceTone(confidence: number | null): Tone {
  if (confidence === null) return "gray";
  if (confidence >= 0.85) return "green";
  if (confidence >= 0.6) return "yellow";
  return "red";
}

export function formatConfidence(confidence: number | null): string {
  if (confidence === null) return "—";
  return `${Math.round(confidence * 100)}%`;
}

export const STATUS_COPY: Record<ScanStatus, { label: string; tone: Tone }> = {
  pending: { label: "Pending", tone: "gray" },
  success: { label: "Read cleanly", tone: "green" },
  low_confidence: { label: "Needs review", tone: "yellow" },
  failed: { label: "Failed", tone: "red" },
};

export type MatchKey = "mrz" | "label" | "keyword" | "pattern" | "none";

/**
 * How a value was found, and how much that is worth. Ordered strongest first;
 * mirrors QUALITY_RANK in backend/scans/ocr/merge.py.
 */
export const MATCH_COPY: Record<
  MatchKey,
  { label: string; tone: Tone; explanation: string }
> = {
  mrz: {
    label: "Verified",
    tone: "green",
    explanation:
      "Read from the machine-readable zone, and its check digit adds up. This is the only value on the page confirmed by arithmetic rather than by where it sat.",
  },
  label: {
    label: "Labelled",
    tone: "green",
    explanation:
      "The reader returned this as an explicit label and value, rather than us inferring it from position.",
  },
  keyword: {
    label: "Labelled",
    tone: "green",
    explanation: "Found next to a recognised label on the document.",
  },
  pattern: {
    label: "Unverified",
    tone: "yellow",
    explanation:
      "No label was found, so this was guessed by pattern from anywhere on the document. Confirm it before accepting.",
  },
  none: {
    label: "Not found",
    tone: "gray",
    explanation: "Neither a label nor a matching pattern was found.",
  },
};

export function matchKey(quality: MatchQuality): MatchKey {
  return quality ?? "none";
}

/**
 * A keyword match yields "B"; a pattern match returns the whole regex match,
 * so the literal word survives as "CLASS B". Strip it for display.
 * See extract_regex in backend/scans/ocr/parsers/base.py — it uses group(0).
 */
export function normalizeLicenseClass(value: string | null): string | null {
  if (!value) return value;
  return value.replace(/^\s*class\b[:\s]*/i, "").trim() || value;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDuration(ms: number | null): string | null {
  if (ms === null) return null;
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/**
 * Format a timestamp for display.
 *
 * The locale is pinned rather than left to the runtime: the server and the
 * browser can resolve different locales, which would change the field order
 * and break hydration. Day-first also matches the DD/MM dates printed on the
 * documents themselves.
 *
 * `timeZone` is left undefined for the reader's own zone; pass "UTC" for a
 * value the server and client are guaranteed to agree on.
 */
export function formatTimestamp(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    ...(timeZone ? { timeZone } : {}),
  }).format(date);
}
