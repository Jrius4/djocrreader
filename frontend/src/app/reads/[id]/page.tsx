import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { ResultPanel } from "@/components/results/ResultPanel";
import { ServiceUnavailable } from "@/components/ui/ServiceUnavailable";
import { ApiError, getVisionRead } from "@/lib/api";
import { DOCUMENT_SPECS } from "@/lib/document-specs";
import type { VisionReadDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

/**
 * A read from the vision pipeline. Separate from /scans/[id] because the two
 * pipelines store their results in separate tables; the panel itself is shared.
 */
export default async function VisionReadPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const numericId = Number(id);
  if (!Number.isInteger(numericId)) notFound();

  // Fetch inside the try; build JSX outside it. notFound() throws, so it has
  // to be called after the catch or it would be swallowed.
  let read: VisionReadDetail | null = null;
  let missing = false;
  try {
    read = await getVisionRead(numericId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) missing = true;
  }

  if (missing) notFound();
  if (!read) return <ServiceUnavailable />;

  const spec = DOCUMENT_SPECS[read.document_type];

  return (
    <div className="space-y-6">
      <Link
        href="/scans"
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-fg-2 hover:text-fg-1"
      >
        <ArrowLeft className="size-4" aria-hidden />
        All reads
      </Link>
      <div>
        <p className="eyebrow mb-2">{spec.label}</p>
        <h1 className="text-2xl text-fg-1">Read #{read.id}</h1>
      </div>
      <ResultPanel scan={read} spec={spec} />
    </div>
  );
}
