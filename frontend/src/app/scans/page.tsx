import { Card, CardHeader } from "@/components/ui/Card";
import { ButtonLink } from "@/components/ui/Button";
import { ServiceUnavailable } from "@/components/ui/ServiceUnavailable";
import { ScanTable } from "@/components/scans/ScanTable";
import { listScans, listVisionReads } from "@/lib/api";
import type { HistoryItem, Paginated, ScanListItem } from "@/lib/types";

export const metadata = { title: "Read history · Document Reader" };
// Always reflect the live backend rather than a build-time snapshot.
export const dynamic = "force-dynamic";

/**
 * Tag rows with where they came from and where their detail view lives.
 *
 * The two pipelines store their reads in separate tables, so the unified
 * history is assembled here rather than in the backend. That is the honest
 * cost of the vision module being standalone, and it is confined to this file.
 */
function toHistory(
  rows: ScanListItem[],
  fallbackEngine: HistoryItem["engine"],
  route: string,
): HistoryItem[] {
  return rows.map((row) => ({
    ...row,
    engine: row.engine ?? fallbackEngine,
    detailHref: `${route}/${row.id}`,
  }));
}

export default async function ScansPage() {
  // Fetch inside the try; build JSX outside it, so a render-time error is
  // never swallowed by this catch.
  let scans: Paginated<ScanListItem> | null = null;
  let reads: Paginated<ScanListItem> | null = null;
  try {
    scans = await listScans(1);
  } catch {
    scans = null;
  }
  try {
    reads = await listVisionReads(1);
  } catch {
    // The vision app may be unreachable while /api/scans/ is fine. That is a
    // partial history, not a dead service — do not blank the page for it.
    reads = null;
  }

  if (!scans && !reads) return <ServiceUnavailable />;

  const rows: HistoryItem[] = [
    ...toHistory(scans?.results ?? [], "tesseract", "/scans"),
    ...toHistory(reads?.results ?? [], "glm", "/reads"),
  ].sort((a, b) => b.created_at.localeCompare(a.created_at));

  const total = (scans?.count ?? 0) + (reads?.count ?? 0);

  return (
    <div className="space-y-6">
      <div>
        <p className="eyebrow mb-2">History</p>
        <h1 className="text-2xl text-fg-1">Recent reads</h1>
      </div>
      <Card>
        <CardHeader
          eyebrow="All documents"
          title={`${total} read${total === 1 ? "" : "s"}`}
          description="Newest first, across every reader. Failed reads are recorded too."
        />
        {rows.length > 0 ? (
          <ScanTable scans={rows} />
        ) : (
          <div className="px-5 py-12 text-center">
            <p className="text-sm text-fg-2">Nothing read yet.</p>
            <div className="mt-4 flex flex-wrap justify-center gap-3">
              <ButtonLink href="/scan/national-id">Read an ID</ButtonLink>
              <ButtonLink href="/scan/drivers-license" variant="secondary">
                Read a license
              </ButtonLink>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
