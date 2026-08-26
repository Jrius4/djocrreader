"use client";

import { FileText } from "lucide-react";
import { resolveMediaUrl } from "@/lib/api";

/**
 * Uses a plain <img> rather than next/image: the media host is a runtime env
 * var, so it cannot be declared in next.config remotePatterns at build time.
 */
export function ScanPreview({ file, label }: { file: string; label?: string }) {
  const url = resolveMediaUrl(file);
  const isPdf = /\.pdf(\?|$)/i.test(file);

  if (!url) return null;

  const caption = label ? <p className="eyebrow mb-1.5">{label}</p> : null;

  if (isPdf) {
    return (
      <div>
        {caption}
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-3 rounded-lg border border-line bg-bg-sunken px-4 py-4 text-sm hover:border-line-strong"
        >
          <FileText className="size-8 shrink-0 text-fg-3" aria-hidden />
          <span>
            <span className="block font-semibold text-fg-1">PDF document</span>
            <span className="block text-xs text-fg-3">Open in a new tab</span>
          </span>
        </a>
      </div>
    );
  }

  return (
    <div>
      {caption}
      <a href={url} target="_blank" rel="noreferrer" className="block">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt={
            label
              ? `The uploaded ${label.toLowerCase()}`
              : "The uploaded document"
          }
          className="w-full rounded-lg border border-line bg-bg-sunken object-contain"
        />
      </a>
    </div>
  );
}
