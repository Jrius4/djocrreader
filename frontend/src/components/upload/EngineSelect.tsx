"use client";

import { Check, Cpu, Zap } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { cn } from "@/components/ui/cn";
import { ENGINE_BADGE } from "@/lib/engines";
import type { EngineInfo } from "@/lib/types";

/**
 * Which engine reads the document.
 *
 * Unavailable engines are shown disabled with the backend's reason rather than
 * hidden: "PaddleOCR has no macOS wheel" and "GLM_OCR_URL is not configured"
 * are both things an operator needs to see, and silently offering fewer
 * options than they configured is how that goes unnoticed for a week.
 */
export function EngineSelect({
  engines,
  selected,
  onSelect,
  disabled = false,
}: {
  engines: EngineInfo[];
  selected: EngineInfo | null;
  onSelect: (engine: EngineInfo) => void;
  disabled?: boolean;
}) {
  if (engines.length === 0) return null;

  return (
    <fieldset className="space-y-2.5">
      <legend className="eyebrow mb-2">Reader</legend>
      <div className="grid gap-2.5 sm:grid-cols-2">
        {engines.map((engine) => {
          const active = selected?.name === engine.name;
          const blocked = disabled || !engine.available;
          return (
            <button
              key={engine.name}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={blocked}
              onClick={() => onSelect(engine)}
              title={engine.available ? undefined : engine.unavailable_reason}
              className={cn(
                "rounded-lg border p-3.5 text-left transition-colors",
                active
                  ? "border-primary bg-primary-lightest"
                  : "border-line-muted bg-bg-muted",
                blocked
                  ? "cursor-not-allowed opacity-55"
                  : "hover:border-primary/60",
              )}
            >
              <span className="flex items-center gap-2">
                {engine.needs_warmup ? (
                  <Cpu className="size-4 shrink-0 text-fg-3" aria-hidden />
                ) : (
                  <Zap className="size-4 shrink-0 text-fg-3" aria-hidden />
                )}
                <span className="text-sm font-semibold text-fg-1">
                  {engine.label}
                </span>
                {ENGINE_BADGE[engine.name] ? (
                  <Badge tone="gray">{ENGINE_BADGE[engine.name]}</Badge>
                ) : null}
                {active ? (
                  <Check className="ml-auto size-4 text-primary" aria-hidden />
                ) : null}
              </span>

              <span className="mt-1.5 block text-xs text-fg-2">
                {engine.available
                  ? engine.description
                  : engine.unavailable_reason}
              </span>

              {engine.available && engine.cost_note ? (
                <span className="mt-1.5 block text-[11px] text-fg-3">
                  {engine.cost_note}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}
