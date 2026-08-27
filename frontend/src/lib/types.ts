/**
 * Mirrors the DRF contract in backend/scans/serializers.py.
 * Verified against a live server, not against the docs — the recorded plan
 * in docs/superpowers/ describes an async Celery API that was never built.
 */

export type DocumentType = "national_id" | "drivers_license";

/** `pending` exists on the model but the sync view never returns it. */
export type ScanStatus = "pending" | "success" | "low_confidence" | "failed";

/**
 * How a value was found, weakest to strongest. Shared across both pipelines —
 * see QUALITY_RANK in backend/scans/ocr/merge.py.
 * - `pattern` — an unanchored regex swept the whole document. The fallback for
 *   id/license numbers is `[A-Z0-9]{6,16}`, which happily matches REPUBLIC.
 * - `keyword` — anchored to a recognised label. Trustworthy.
 * - `label` — the vision model emitted this as an explicit label/value pair,
 *   rather than us inferring it from geometry.
 * - `mrz` — read from the machine-readable zone with its ICAO check digit
 *   validated. The only tier backed by arithmetic instead of proximity.
 * - `null` — not found at all.
 */
export type MatchQuality = "pattern" | "keyword" | "label" | "mrz" | null;

/** Which face of the document a value was read from. */
export type DocumentSide = "front" | "back";

export interface ExtractedField {
  value: string | null;
  confidence: number;
  matched_by: MatchQuality;
  /** Null when the field was not found on either side. */
  side: DocumentSide | null;
  /**
   * The printed value contradicts a check-digit-verified MRZ value. Only ever
   * set by the vision pipeline; a real signal, not a formatting difference.
   */
  disagrees_with_mrz?: boolean;
}

export interface NationalIdFields {
  full_name: ExtractedField;
  id_number: ExtractedField;
  date_of_birth: ExtractedField;
  sex: ExtractedField;
  date_of_issue: ExtractedField;
  address: ExtractedField;
}

export interface DriversLicenseFields {
  full_name: ExtractedField;
  license_number: ExtractedField;
  date_of_birth: ExtractedField;
  expiry_date: ExtractedField;
  license_class: ExtractedField;
  address: ExtractedField;
}

interface ScanBase {
  id: number;
  status: ScanStatus;
  /** The front — always present. */
  file: string;
  /** The back — null when only one side was uploaded. */
  back_file: string | null;
  raw_ocr_text: string;
  overall_confidence: number | null;
  error_message: string;
  processing_time_ms: number | null;
  created_at: string;
}

/**
 * Discriminated on document_type, so reading `license_number` off a national
 * ID is a compile error rather than a runtime undefined.
 */
export type ScanDetail =
  | (ScanBase & { document_type: "national_id"; extracted_fields: NationalIdFields })
  | (ScanBase & {
      document_type: "drivers_license";
      extracted_fields: DriversLicenseFields;
    });

export interface ScanListItem {
  id: number;
  document_type: DocumentType;
  status: ScanStatus;
  file: string;
  back_file: string | null;
  overall_confidence: number | null;
  created_at: string;
  /** Absent on /api/scans/ rows, which predate the catalog. */
  engine?: EngineName;
}

/**
 * A row in the unified history. The two pipelines store their reads in
 * separate tables, so the list page fetches both and tags each row with where
 * its detail view lives.
 */
export interface HistoryItem extends ScanListItem {
  engine: EngineName;
  detailHref: string;
}

/** Which engine read a document. Mirrors GET /api/engines/. */
export type EngineName = "tesseract" | "paddle" | "glm" | "ollama";

/**
 * One entry from the engine catalog. `route` is what keeps the upload form
 * simple: the selector posts to whichever endpoint the chosen engine names,
 * so a third pipeline is a catalog entry rather than a branch in the UI.
 */
export interface EngineInfo {
  name: EngineName;
  label: string;
  description: string;
  route: string;
  available: boolean;
  /** Why it cannot be used here. Never contains a credential. */
  unavailable_reason: string;
  is_default: boolean;
  /** True when a cold start is worth pre-empting with warmEngine(). */
  needs_warmup: boolean;
  cost_note: string;
  /** Client-side ceiling. A GPU reader may spend most of a minute waking. */
  timeout_ms: number;
}

/**
 * What the warm-up probe found. `key_rejected` is only ever true when the
 * endpoint actually answered 401 — a probe that could not connect proves
 * nothing about the credential and leaves it false.
 */
export interface WakeResult {
  warming: boolean;
  available: boolean;
  woke?: boolean;
  key_rejected?: boolean;
  message?: string;
}

/** One check digit's verdict, keyed by the field it protects. */
export interface MrzChecks {
  document_number: boolean;
  date_of_birth: boolean;
  expiry_date: boolean;
  composite: boolean;
}

export interface MrzBlock {
  format: "td1" | "td3";
  lines: string[];
  document_number: string;
  /** Every check digit passed. */
  is_valid: boolean;
  checks: MrzChecks;
}

export interface RawMarkdownPage {
  label: string;
  side: DocumentSide;
  page_number: number;
  /** The model's answer byte for byte. Everything else is derived from it. */
  markdown: string;
}

interface VisionReadBase extends ScanBase {
  engine: EngineName;
  model_name: string;
  /** Null when the document carries no machine-readable zone. */
  mrz: MrzBlock | null;
  raw_markdown: RawMarkdownPage[];
  error_code: string;
  prompt_tokens: number;
  completion_tokens: number;
}

/**
 * A read from the vision pipeline. Deliberately a superset of ScanDetail, so
 * one result panel renders either source instead of forking into two.
 */
export type VisionReadDetail =
  | (VisionReadBase & {
      document_type: "national_id";
      extracted_fields: NationalIdFields;
    })
  | (VisionReadBase & {
      document_type: "drivers_license";
      extracted_fields: DriversLicenseFields;
    });

/** Whatever the upload form got back, whichever pipeline answered. */
export type ReadResult = ScanDetail | VisionReadDetail;

/** Narrows a result to the vision shape without reaching for `any`. */
export function isVisionRead(result: ReadResult): result is VisionReadDetail {
  return "raw_markdown" in result;
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export type FieldKey = keyof NationalIdFields | keyof DriversLicenseFields;
