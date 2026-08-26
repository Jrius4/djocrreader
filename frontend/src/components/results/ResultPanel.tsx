"use client";

import { useMemo, useState } from "react";
import { Check, ClipboardCopy, Info, TriangleAlert } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/Card";
import { Timestamp } from "@/components/ui/Timestamp";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { ConfidenceBadge } from "./ConfidenceBadge";
import { FieldRow } from "./FieldRow";
import { RawTextDisclosure } from "./RawTextDisclosure";
import { RawMarkdownDisclosure } from "./RawMarkdownDisclosure";
import { MrzBand } from "./MrzBand";
import { ScanPreview } from "./ScanPreview";
import type { DocumentSpec } from "@/lib/document-specs";
import {
  STATUS_COPY,
  formatDuration,
  normalizeLicenseClass,
} from "@/lib/format";
import type { ExtractedField, ReadResult } from "@/lib/types";
import { isVisionRead } from "@/lib/types";

function fieldOf(scan: ReadResult, key: string): ExtractedField {
  // The union is narrowed by document_type at the call site; index into it
  // generically so one panel renders either schema.
  const fields = scan.extracted_fields as unknown as Record<string, ExtractedField>;
  return (
    fields?.[key] ?? { value: null, confidence: 0, matched_by: null, side: null }
  );
}

/**
 * Renders a finished read from either pipeline.
 *
 * The two share field keys and provenance vocabulary, so almost everything
 * here is common. What only a vision read has — the MRZ band and the model's
 * raw markdown — is additive rather than a second panel.
 */
export function ResultPanel({
  scan,
  spec,
}: {
  scan: ReadResult;
  spec: DocumentSpec;
}) {
  const vision = isVisionRead(scan) ? scan : null;
  const initial = useMemo(() => {
    const seed: Record<string, string> = {};
    for (const fieldSpec of spec.fields) {
      const raw = fieldOf(scan, fieldSpec.key).value;
      seed[fieldSpec.key] =
        (fieldSpec.key === "license_class" ? normalizeLicenseClass(raw) : raw) ?? "";
    }
    return seed;
  }, [scan, spec]);

  const [values, setValues] = useState<Record<string, string>>(initial);
  const [copied, setCopied] = useState(false);

  const hasBack = Boolean(scan.back_file);
  const status = STATUS_COPY[scan.status];
  const duration = formatDuration(scan.processing_time_ms);
  const editedKeys = spec.fields
    .map((f) => f.key)
    .filter((key) => values[key] !== initial[key]);

  const unverified = spec.fields.filter(
    (f) => fieldOf(scan, f.key).matched_by === "pattern",
  );
  const verified = spec.fields.filter(
    (f) => fieldOf(scan, f.key).matched_by === "mrz",
  );
  const contradicted = spec.fields.filter(
    (f) => fieldOf(scan, f.key).disagrees_with_mrz,
  );
  const missing = spec.fields.filter((f) => fieldOf(scan, f.key).value === null);
  const fromBack = spec.fields.filter(
    (f) => fieldOf(scan, f.key).side === "back",
  ).length;

  async function copyJson() {
    await navigator.clipboard.writeText(JSON.stringify(values, null, 2));
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div className="space-y-5" aria-live="polite">
      {scan.status === "low_confidence" ? (
        <Alert tone="yellow" icon={<TriangleAlert className="size-4" />}>
          <strong className="font-semibold">Read with low confidence.</strong>{" "}
          The engine either scored below 60% or matched nothing it recognised.
          Check every field against the document before accepting.
        </Alert>
      ) : null}

      {contradicted.length > 0 ? (
        <Alert tone="red" icon={<TriangleAlert className="size-4" />}>
          <strong className="font-semibold">
            {contradicted.length} printed value
            {contradicted.length > 1 ? "s disagree" : " disagrees"} with the
            machine-readable zone.
          </strong>{" "}
          The zone&rsquo;s check digits pass, so{" "}
          {contradicted.map((f) => f.label.toLowerCase()).join(", ")} was either
          misread on the face of the document, or the two do not match. Compare
          both against the original.
        </Alert>
      ) : null}

      {scan.status === "success" && unverified.length > 0 ? (
        <Alert tone="yellow" icon={<Info className="size-4" />}>
          <strong className="font-semibold">
            {unverified.length} field{unverified.length > 1 ? "s were" : " was"}{" "}
            guessed by pattern.
          </strong>{" "}
          No label was found nearby, so{" "}
          {unverified.map((f) => f.label.toLowerCase()).join(", ")} came from a
          document-wide regex. Confirm before accepting.
        </Alert>
      ) : null}

      {vision?.mrz ? <MrzBand mrz={vision.mrz} /> : null}

      <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
        <Card>
          <CardHeader
            eyebrow={spec.label}
            title="Extracted fields"
            description="Correct anything the engine got wrong — edits stay on this page."
            action={
              <Button variant="secondary" onClick={copyJson}>
                {copied ? (
                  <Check className="size-4 text-success" aria-hidden />
                ) : (
                  <ClipboardCopy className="size-4" aria-hidden />
                )}
                {copied ? "Copied" : "Copy JSON"}
              </Button>
            }
          />
          <div className="grid gap-5 p-5 sm:grid-cols-2">
            {spec.fields.map((fieldSpec) => (
              <FieldRow
                key={fieldSpec.key}
                spec={fieldSpec}
                field={fieldOf(scan, fieldSpec.key)}
                value={values[fieldSpec.key] ?? ""}
                edited={editedKeys.includes(fieldSpec.key)}
                showSide={hasBack}
                onChange={(next) =>
                  setValues((prev) => ({ ...prev, [fieldSpec.key]: next }))
                }
              />
            ))}
          </div>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader eyebrow="Summary" title="This scan" />
            <dl className="space-y-3 p-5 text-sm">
              <Row label="Result">
                <Badge tone={status.tone} dot>
                  {status.label}
                </Badge>
              </Row>
              <Row label="Read quality">
                <ConfidenceBadge confidence={scan.overall_confidence} label="" />
              </Row>
              <Row label="Fields found">
                <span className="text-fg-1">
                  {spec.fields.length - missing.length} of {spec.fields.length}
                </span>
              </Row>
              {verified.length > 0 ? (
                <Row label="Check-digit verified">
                  <Badge tone="green">
                    {verified.length} field{verified.length === 1 ? "" : "s"}
                  </Badge>
                </Row>
              ) : null}
              {vision ? (
                <Row label="Read by">
                  <span className="text-fg-2">
                    {vision.model_name || vision.engine}
                  </span>
                </Row>
              ) : null}
              {hasBack ? (
                <Row label="From the back">
                  <span className="text-fg-2">
                    {fromBack} field{fromBack === 1 ? "" : "s"}
                  </span>
                </Row>
              ) : null}
              {duration ? (
                <Row label="Processed in">
                  <span className="text-fg-2">{duration}</span>
                </Row>
              ) : null}
              <Row label="Scanned">
                <Timestamp iso={scan.created_at} className="text-fg-2" />
              </Row>
              <Row label="Reference">
                <span className="font-mono text-xs text-fg-2">#{scan.id}</span>
              </Row>
            </dl>
          </Card>

          <Card className="overflow-hidden">
            <CardHeader
              eyebrow="Source"
              title={hasBack ? "Uploaded sides" : "Uploaded document"}
            />
            <div className="space-y-3 p-4">
              <ScanPreview file={scan.file} label={hasBack ? "Front" : undefined} />
              {scan.back_file ? (
                <ScanPreview file={scan.back_file} label="Back" />
              ) : null}
            </div>
          </Card>
        </div>
      </div>

      <RawTextDisclosure text={scan.raw_ocr_text} />
      {vision ? <RawMarkdownDisclosure pages={vision.raw_markdown} /> : null}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-fg-3">{label}</dt>
      <dd className="text-right">{children}</dd>
    </div>
  );
}

function Alert({
  tone,
  icon,
  children,
}: {
  tone: "yellow" | "red";
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  const styles =
    tone === "yellow"
      ? "bg-badge-yellow text-badge-yellow-ink"
      : "bg-badge-red text-badge-red-ink";
  return (
    <div className={`flex items-start gap-2.5 rounded-lg px-4 py-3.5 text-sm ${styles}`}>
      <span className="mt-0.5 shrink-0" aria-hidden>
        {icon}
      </span>
      <p>{children}</p>
    </div>
  );
}
