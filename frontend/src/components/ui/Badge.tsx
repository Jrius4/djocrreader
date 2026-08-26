import type { ReactNode } from "react";
import { cn } from "./cn";
import type { Tone } from "@/lib/format";

/** Tint / ink pairs lifted from the design system's badge preview. */
const TONES: Record<Tone, string> = {
  green: "bg-badge-green text-badge-green-ink",
  yellow: "bg-badge-yellow text-badge-yellow-ink",
  red: "bg-badge-red text-badge-red-ink",
  blue: "bg-badge-blue text-badge-blue-ink",
  gray: "bg-badge-gray text-badge-gray-ink",
};

export function Badge({
  tone = "gray",
  dot = false,
  children,
  className,
  title,
}: {
  tone?: Tone;
  dot?: boolean;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap",
        TONES[tone],
        className,
      )}
    >
      {dot ? (
        <span
          aria-hidden
          className="size-1.5 rounded-full bg-current"
        />
      ) : null}
      {children}
    </span>
  );
}
