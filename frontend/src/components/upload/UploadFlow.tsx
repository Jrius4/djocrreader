"use client";

import { useEffect, useRef, useState } from "react";
import { CircleAlert, RotateCcw, ScanLine } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Spinner } from "@/components/ui/Spinner";
import { SideSlot } from "./SideSlot";
import { EngineSelect } from "./EngineSelect";
import { validateFile } from "./Dropzone";
import { ResultPanel } from "@/components/results/ResultPanel";
import { ApiError, listEngines, uploadDocument, warmEngine } from "@/lib/api";
import { preferredEngine, uploadTimeout, waitingCopy } from "@/lib/engines";
import type { DocumentSpec } from "@/lib/document-specs";
import type { EngineInfo, ReadResult } from "@/lib/types";

type Phase = "idle" | "uploading" | "done" | "error";

export function UploadFlow({ spec }: { spec: DocumentSpec }) {
  const [front, setFront] = useState<File | null>(null);
  const [back, setBack] = useState<File | null>(null);
  const [frontError, setFrontError] = useState<string | null>(null);
  const [backError, setBackError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [scan, setScan] = useState<ReadResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [engine, setEngine] = useState<EngineInfo | null>(null);
  /** Set only when the warm-up probe actually saw a 401. */
  const [keyRejected, setKeyRejected] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // The catalog decides what this deployment can actually do, so the form
  // cannot know its own options until it has loaded. A failure here is not
  // worth an error state: the upload still works on the server's default.
  useEffect(() => {
    const controller = new AbortController();
    listEngines(controller.signal)
      .then((available) => {
        setEngines(available);
        setEngine((current) => current ?? preferredEngine(available));
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  function selectEngine(next: EngineInfo) {
    setEngine(next);
    setError(null);
    setKeyRejected(null);
    if (!next.needs_warmup) return;

    // Start the GPU booting now, while files are still being chosen — a cold
    // start costs ~30s, and this is the only moment it is free to spend.
    //
    // The probe is also the earliest point a rejected API key can surface. A
    // wrong key fails every upload identically, so saying it here beats
    // letting someone pick two files and wait out a doomed request.
    void warmEngine(next.name).then((result) => {
      if (result?.key_rejected) setKeyRejected(result.message ?? "");
    });
  }

  function reset() {
    abortRef.current?.abort();
    setFront(null);
    setBack(null);
    setFrontError(null);
    setBackError(null);
    setScan(null);
    setError(null);
    setPhase("idle");
  }

  function select(side: "front" | "back", next: File) {
    const problem = validateFile(next);
    const setFile = side === "front" ? setFront : setBack;
    const setSideError = side === "front" ? setFrontError : setBackError;
    setFile(next);
    setSideError(problem);
    setScan(null);
    setError(null);
    setPhase("idle");
  }

  function clear(side: "front" | "back") {
    if (side === "front") {
      setFront(null);
      setFrontError(null);
    } else {
      setBack(null);
      setBackError(null);
    }
    setError(null);
    setPhase("idle");
  }

  async function submit() {
    if (!front || frontError || backError) return;

    setPhase("uploading");
    setError(null);

    // Reading runs inline on the server with no timeout of its own, and two
    // sides take roughly twice as long, so the client has to give up. The
    // ceiling is per engine: a GPU reader may spend most of a minute waking
    // before it starts, and a shared 60s would abort every cold start.
    const controller = new AbortController();
    abortRef.current = controller;
    const timer = setTimeout(() => controller.abort(), uploadTimeout(engine));

    try {
      const result = await uploadDocument(front, spec.type, {
        back,
        engine,
        signal: controller.signal,
      });
      setScan(result);
      setPhase("done");
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Something went wrong reading that document.",
      );
      setPhase("error");
    } finally {
      clearTimeout(timer);
      abortRef.current = null;
    }
  }

  const busy = phase === "uploading";
  const blocked = !front || !!frontError || !!backError;

  if (phase === "done" && scan) {
    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="text-sm text-fg-2">
            Read from <span className="font-semibold text-fg-1">{front?.name}</span>
            {back ? (
              <>
                {" "}and <span className="font-semibold text-fg-1">{back.name}</span>
              </>
            ) : null}
          </p>
          <Button variant="secondary" onClick={reset}>
            <RotateCcw className="size-4" aria-hidden />
            Scan another
          </Button>
        </div>
        <ResultPanel scan={scan} spec={spec} />
      </div>
    );
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_300px]">
      <Card>
        <CardHeader
          eyebrow={spec.label}
          title="Upload the document"
          description={spec.blurb}
        />
        <div className="space-y-4 p-5">
          <EngineSelect
            engines={engines}
            selected={engine}
            onSelect={selectEngine}
            disabled={busy}
          />

          <div className="grid gap-4 sm:grid-cols-2">
            <SideSlot
              label="Front"
              description={spec.frontHint}
              file={front}
              onSelect={(file) => select("front", file)}
              onClear={() => clear("front")}
              disabled={busy}
              error={frontError}
            />
            <SideSlot
              label="Back"
              optional
              description={spec.backHint}
              file={back}
              onSelect={(file) => select("back", file)}
              onClear={() => clear("back")}
              disabled={busy}
              error={backError}
            />
          </div>

          <div aria-live="polite" className="space-y-2">
            {keyRejected !== null ? (
              <p className="flex items-start gap-2 rounded-lg bg-badge-red px-3.5 py-3 text-sm text-badge-red-ink">
                <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  <strong className="font-semibold">
                    {engine?.label} rejected this deployment&rsquo;s API key.
                  </strong>{" "}
                  {keyRejected ||
                    "Reads with this reader will fail until it is corrected."}
                </span>
              </p>
            ) : null}
            {[frontError, backError, error].filter(Boolean).map((message) => (
              <p
                key={message}
                className="flex items-start gap-2 rounded-lg bg-badge-red px-3.5 py-3 text-sm text-badge-red-ink"
              >
                <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>{message}</span>
              </p>
            ))}
            {busy ? (
              <p className="flex items-center gap-2.5 rounded-lg bg-badge-blue px-3.5 py-3 text-sm text-badge-blue-ink">
                <Spinner />
                {waitingCopy(engine, Boolean(back))}
              </p>
            ) : null}
          </div>

          <div className="flex items-center justify-between gap-4">
            <p className="text-xs text-fg-3">
              {back
                ? "Both sides will be read and their fields merged."
                : "The back is optional — add it if the front is missing details."}
            </p>
            <Button onClick={submit} disabled={blocked || busy}>
              {busy ? <Spinner /> : <ScanLine className="size-4" aria-hidden />}
              {busy ? "Reading…" : spec.cta}
            </Button>
          </div>
        </div>
      </Card>

      <Card className="h-fit">
        <CardHeader eyebrow="For a clean read" title="Tips" />
        <ul className="space-y-3 p-5 text-sm text-fg-2">
          {spec.guidance.map((tip) => (
            <li key={tip} className="flex gap-2.5">
              <span
                aria-hidden
                className="mt-1.5 size-1.5 shrink-0 rounded-full bg-primary"
              />
              <span>{tip}</span>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
