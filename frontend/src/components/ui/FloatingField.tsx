"use client";

import { useId } from "react";
import { cn } from "./cn";

/**
 * The design system's floating-label input: 56px tall, label parked over the
 * value and floating to 11px/600 on focus-or-filled.
 *
 * Uses the `placeholder=" "` + `:not(:placeholder-shown)` trick so the filled
 * state is pure CSS and stays correct without tracking value in React.
 */
export function FloatingField({
  label,
  value,
  onChange,
  mono = false,
  multiline = false,
  invalid = false,
  hint,
  trailing,
  readOnly = false,
}: {
  label: string;
  value: string;
  onChange?: (value: string) => void;
  mono?: boolean;
  multiline?: boolean;
  invalid?: boolean;
  hint?: string;
  trailing?: React.ReactNode;
  readOnly?: boolean;
}) {
  const id = useId();
  const hintId = `${id}-hint`;

  const fieldClass = cn(
    "peer w-full rounded-lg border bg-paper px-3.5 pb-1.5 pt-6 text-sm text-fg-1",
    "transition-colors duration-150 outline-none",
    "focus:border-primary focus:shadow-[0_0_0_3px_rgba(104,117,245,0.15)]",
    invalid ? "border-danger" : "border-line",
    mono && "font-mono tracking-tight",
    trailing ? "pr-11" : undefined,
    multiline ? "min-h-24 resize-y" : "h-14",
  );

  const labelClass = cn(
    "pointer-events-none absolute left-3.5 origin-left text-sm text-fg-3",
    "transition-all duration-150",
    multiline ? "top-4" : "top-4",
    // Floated state: focused, or filled (placeholder not shown).
    "peer-focus:top-2 peer-focus:text-[11px] peer-focus:font-semibold peer-focus:text-primary",
    "peer-[&:not(:placeholder-shown)]:top-2 peer-[&:not(:placeholder-shown)]:text-[11px]",
    "peer-[&:not(:placeholder-shown)]:font-semibold peer-[&:not(:placeholder-shown)]:text-fg-2",
    invalid && "text-danger",
  );

  return (
    <div>
      <div className="relative">
        {multiline ? (
          <textarea
            id={id}
            className={fieldClass}
            placeholder=" "
            value={value}
            readOnly={readOnly}
            aria-describedby={hint ? hintId : undefined}
            onChange={(event) => onChange?.(event.target.value)}
          />
        ) : (
          <input
            id={id}
            type="text"
            className={fieldClass}
            placeholder=" "
            value={value}
            readOnly={readOnly}
            aria-describedby={hint ? hintId : undefined}
            onChange={(event) => onChange?.(event.target.value)}
          />
        )}
        <label htmlFor={id} className={labelClass}>
          {label}
        </label>
        {trailing ? (
          <div className="absolute right-2 top-1/2 -translate-y-1/2">{trailing}</div>
        ) : null}
      </div>
      {hint ? (
        <p id={hintId} className={cn("mt-1.5 text-xs", invalid ? "text-danger" : "text-fg-3")}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}
