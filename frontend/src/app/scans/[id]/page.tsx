import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { ResultPanel } from "@/components/results/ResultPanel";
import { ServiceUnavailable } from "@/components/ui/ServiceUnavailable";
import { ApiError, getScan } from "@/lib/api";
import { DOCUMENT_SPECS } from "@/lib/document-specs";
import type { ScanDetail } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function ScanDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const numericId = Number(id);
  if (!Number.isInteger(numericId)) notFound();

  // Fetch inside the try; build JSX outside it. notFound() throws, so it has
  // to be called after the catch or it would be swallowed.
  let scan: ScanDetail | null = null;
  let missing = false;
  try {
    scan = await getScan(numericId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) missing = true;
  }

  if (missing) notFound();
  if (!scan) return <ServiceUnavailable />;

  const spec = DOCUMENT_SPECS[scan.document_type];

  return (
    <div className="space-y-6">
      <Link
        href="/scans"
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-fg-2 hover:text-fg-1"
      >
        <ArrowLeft className="size-4" aria-hidden />
        All scans
      </Link>
      <div>
        <p className="eyebrow mb-2">{spec.label}</p>
        <h1 className="text-2xl text-fg-1">Scan #{scan.id}</h1>
      </div>
      <ResultPanel scan={scan} spec={spec} />
    </div>
  );
}
