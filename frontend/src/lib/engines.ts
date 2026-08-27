import type { EngineInfo, EngineName } from "./types";
import { UPLOAD_TIMEOUT_MS } from "./api";

/**
 * Presentation for the engine catalog.
 *
 * The catalog itself is the source of truth for what exists and whether it
 * works — this file only decides how each option *reads* to someone choosing
 * one. The backend already sends a description and a cost note; what it cannot
 * send is a short badge, so that lives here.
 */
export const ENGINE_BADGE: Partial<Record<EngineName, string>> = {
  tesseract: "Local",
  paddle: "Local",
  glm: "GPU",
  ollama: "Local",
};

/** The option a fresh form should land on: the default, if it works. */
export function preferredEngine(engines: EngineInfo[]): EngineInfo | null {
  const usable = engines.filter((engine) => engine.available);
  return usable.find((engine) => engine.is_default) ?? usable[0] ?? null;
}

/**
 * How long the client waits before giving up.
 *
 * A local engine either answers in seconds or is broken. A GPU reader may
 * spend ~48s waking from a scale-to-zero snapshot before it starts reading, so
 * a shared ceiling would abort every cold start as a failure.
 */
export function uploadTimeout(engine: EngineInfo | null): number {
  return engine?.timeout_ms ?? UPLOAD_TIMEOUT_MS;
}

/** What to tell someone who is waiting on this engine. */
export function waitingCopy(engine: EngineInfo | null, hasBack: boolean): string {
  const target = hasBack ? "both sides" : "the document";
  if (engine?.needs_warmup) {
    return `Reading ${target} on a GPU. If the engine was idle it has to wake first, which can take about 30 seconds.`;
  }
  return `Reading ${target} — this runs on the server and can take a few seconds.`;
}
