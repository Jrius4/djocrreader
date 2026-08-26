"use client";

import { Check, Copy, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { FloatingField } from "@/components/ui/FloatingField";
import { MatchQualityBadge } from "./MatchQualityBadge";
import { ConfidenceBadge } from "./ConfidenceBadge";
import type { FieldSpec } from "@/lib/document-specs";
import type { ExtractedField } from "@/lib/types";
import { cn } from "@/components/ui/cn";

export function FieldRow({
  spec,
  field,
  value,
  onChange,
  edited,
  showSide = false,
}: {
  spec: FieldSpec;
  field: ExtractedField;
  value: string;
  onChange: (next: string) => void;
  edited: boolean;
  /** Only meaningful when both sides were uploaded. */
  showSide?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const missing = field.value === null;
  // A critical field guessed by an unanchored regex is the single most
  // likely thing on this screen to be silently wrong.
  const needsConfirmation = spec.critical && field.matched_by === "pattern";
  // Different problem, and a more serious one: the value printed on the
  // document does not match the machine-readable zone, whose check digit
  // passed. That is a misread or a document whose two faces disagree.
  const contradictsMrz = Boolean(field.disagrees_with_mrz);

  async function copy() {
    if (!value) return;
    await navigator.clipboard.writeText(value);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className={cn(spec.span === 2 && "sm:col-span-2")}>
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <span className="eyebrow">{spec.label}</span>
        <MatchQualityBadge quality={field.matched_by} />
        {!missing ? (
          <ConfidenceBadge confidence={field.confidence} label="" />
        ) : null}
        {showSide && field.side ? (
          <span className="text-[11px] font-medium text-fg-3">
            from {field.side}
          </span>
        ) : null}
        {edited ? (
          <span className="text-[11px] font-semibold text-primary">Edited</span>
        ) : null}
      </div>

      <FloatingField
        label={missing && !value ? `${spec.label} — not found` : spec.label}
        value={value}
        onChange={onChange}
        mono={spec.mono}
        multiline={spec.multiline}
        invalid={needsConfirmation || contradictsMrz}
        trailing={
          value ? (
            <button
              type="button"
              onClick={copy}
              aria-label={`Copy ${spec.label}`}
              className="rounded-md p-2 text-fg-3 hover:bg-bg-sunken hover:text-fg-1"
            >
              {copied ? (
                <Check className="size-4 text-success" aria-hidden />
              ) : (
                <Copy className="size-4" aria-hidden />
              )}
            </button>
          ) : null
        }
      />

      {contradictsMrz ? (
        <p className="mt-1.5 flex items-start gap-1.5 text-xs text-badge-red-ink">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            The printed value disagrees with the machine-readable zone, which
            checks out. Compare both against the document before accepting.
          </span>
        </p>
      ) : needsConfirmation ? (
        <p className="mt-1.5 flex items-start gap-1.5 text-xs text-badge-yellow-ink">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            Guessed by pattern, not read from a label. {spec.hint}
          </span>
        </p>
      ) : spec.hint && !missing ? (
        <p className="mt-1.5 text-xs text-fg-3">{spec.hint}</p>
      ) : null}
    </div>
  );
}
