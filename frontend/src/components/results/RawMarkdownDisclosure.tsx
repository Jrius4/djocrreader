"use client";

import { useState } from "react";
import { Check, ChevronRight, Copy } from "lucide-react";
import type { RawMarkdownPage } from "@/lib/types";

/**
 * What the model actually said, verbatim.
 *
 * Distinct from the raw OCR text beside it: that is the normalized line list
 * the extractors read, this is the untouched markdown they read it from. When
 * a field comes out wrong, the difference between the two is usually where the
 * answer is.
 */
export function RawMarkdownDisclosure({ pages }: { pages: RawMarkdownPage[] }) {
  const [copied, setCopied] = useState(false);
  const combined = pages
    .map((page) =>
      pages.length > 1 ? `--- ${page.label} ---\n${page.markdown}` : page.markdown,
    )
    .join("\n\n");

  if (!combined.trim()) return null;

  async function copy() {
    await navigator.clipboard.writeText(combined);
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
        Model output
        <span className="font-normal text-fg-3">
          — the reader&rsquo;s answer before anything was extracted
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
        {pages.map((page) => (
          <div key={`${page.side}-${page.page_number}`} className="mb-4 last:mb-0">
            {pages.length > 1 ? (
              <p className="eyebrow mb-1.5">{page.label}</p>
            ) : null}
            <pre className="max-h-72 overflow-auto rounded-md bg-bg-sunken p-4 font-mono text-xs leading-relaxed whitespace-pre-wrap text-fg-2">
              {page.markdown}
            </pre>
          </div>
        ))}
      </div>
    </details>
  );
}
