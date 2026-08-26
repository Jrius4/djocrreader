import type { DocumentType, FieldKey } from "./types";

export interface FieldSpec {
  key: FieldKey;
  label: string;
  /** Render value in a monospace face — for ID and license numbers. */
  mono?: boolean;
  /**
   * Fields where a wrong value is costly, and where the parser's regex
   * fallback is known to misfire. These get an explicit confirmation prompt
   * when the value was matched by pattern rather than by label.
   */
  critical?: boolean;
  multiline?: boolean;
  /** Grid span out of 2 columns. */
  span?: 1 | 2;
  hint?: string;
}

export interface DocumentSpec {
  type: DocumentType;
  slug: string;
  label: string;
  shortLabel: string;
  /** Button/link text — spelled out, so we never build 'Read a id'. */
  cta: string;
  blurb: string;
  /** Per-slot copy for the two upload dropzones. */
  frontHint: string;
  backHint: string;
  guidance: string[];
  fields: FieldSpec[];
}

/**
 * The two document types share upload mechanics but not field schemas, so
 * the difference lives here once and both routes read from it. Adding a
 * passport is one entry here plus a parser in backend/scans/ocr/parsers/.
 *
 * Field keys must match the parser output exactly — see
 * backend/scans/ocr/parsers/national_id.py and drivers_license.py.
 */
export const DOCUMENT_SPECS: Record<DocumentType, DocumentSpec> = {
  national_id: {
    type: "national_id",
    slug: "national-id",
    label: "National ID",
    shortLabel: "ID",
    cta: "Read an ID",
    blurb:
      "Read the holder, ID number, and issue details from an identity card.",
    frontHint: "Photo side — name, ID number, date of birth",
    backHint: "Usually address and issue date",
    guidance: [
      "Photograph each side with all four corners in frame.",
      "Avoid glare across the ID number — it is the field most often misread.",
      "Add the back if the address or issue date is not on the front.",
      "A flat, straight-on shot beats a perfectly lit angled one.",
    ],
    fields: [
      { key: "full_name", label: "Full name", span: 2 },
      {
        key: "id_number",
        label: "ID number",
        mono: true,
        critical: true,
        hint: "Check character by character against the card.",
      },
      { key: "date_of_birth", label: "Date of birth" },
      { key: "sex", label: "Sex" },
      { key: "date_of_issue", label: "Date of issue" },
      { key: "address", label: "Address", span: 2, multiline: true },
    ],
  },
  drivers_license: {
    type: "drivers_license",
    slug: "drivers-license",
    label: "Driver's License",
    shortLabel: "License",
    cta: "Read a license",
    blurb:
      "Read the holder, license number, class, and expiry from a license.",
    frontHint: "Photo side — name, license number, expiry",
    backHint: "Usually the class and endorsement panel",
    guidance: [
      "Photograph each side with all four corners in frame.",
      "Make sure the expiry date is legible — it drives eligibility.",
      "Add the back if the class panel is printed there.",
      "Multi-page PDFs are fine; every page is read and merged.",
    ],
    fields: [
      { key: "full_name", label: "Full name", span: 2 },
      {
        key: "license_number",
        label: "License number",
        mono: true,
        critical: true,
        hint: "Check character by character against the license.",
      },
      { key: "date_of_birth", label: "Date of birth" },
      {
        key: "expiry_date",
        label: "Expiry date",
        critical: true,
        hint: "Confirm before accepting — an expired license is a hard stop.",
      },
      { key: "license_class", label: "Class" },
      { key: "address", label: "Address", span: 2, multiline: true },
    ],
  },
};

export const DOCUMENT_SPEC_LIST: DocumentSpec[] = [
  DOCUMENT_SPECS.national_id,
  DOCUMENT_SPECS.drivers_license,
];

export function specBySlug(slug: string): DocumentSpec | undefined {
  return DOCUMENT_SPEC_LIST.find((spec) => spec.slug === slug);
}

/** Extensions the backend's ALLOWED_EXTENSIONS accepts, for the file input. */
export const ACCEPTED_MIME =
  "image/jpeg,image/png,image/webp,image/bmp,image/tiff,application/pdf";
export const ACCEPTED_EXTENSIONS = [
  "jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "pdf",
];
/** Mirrors MAX_UPLOAD_SIZE_BYTES in backend/scans/serializers.py. */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
