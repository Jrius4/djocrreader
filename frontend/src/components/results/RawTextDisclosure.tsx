"use client";

import { useState } from "react";
import { Check, ChevronRight, Copy } from "lucide-react";

/** The operator's escape hatch when a field was missed entirely. */
export function RawTextDisclosure({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  if (!text.trim()) return null;

  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <details className="group rounded-lg border border-line bg-paper">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3.5 text-sm font-semibold text-fg-1 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          className="size-4 text-fg-3 transition-transform group-open:rotate-90"
          aria-hidden
        />
        Raw OCR text
        <span className="font-normal text-fg-3">
          — everything the engine read
        </span>
      </summary>
      <div className="border-t border-line px-5 py-4">
        <div className="mb-3 flex justify-end">
          <button
            type="button"
            onClick={copy}
            className="inline-flex items-center gap-1.5 rounded-md border border-line-strong px-2.5 py-1.5 text-xs font-semibold text-fg-2 hover:bg-bg-sunken"
          >
            {copied ? (
              <Check className="size-3.5 text-success" aria-hidden />
            ) : (
              <Copy className="size-3.5" aria-hidden />
            )}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
        <pre className="max-h-72 overflow-auto rounded-md bg-bg-sunken p-4 font-mono text-xs leading-relaxed whitespace-pre-wrap text-fg-2">
          {text}
        </pre>
      </div>
    </details>
  );
}
