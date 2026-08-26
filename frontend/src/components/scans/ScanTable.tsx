import Link from "next/link";
import { Badge } from "@/components/ui/Badge";
import { Timestamp } from "@/components/ui/Timestamp";
import { DOCUMENT_SPECS } from "@/lib/document-specs";
import {
  STATUS_COPY,
  confidenceTone,
  formatConfidence,
} from "@/lib/format";
import type { HistoryItem } from "@/lib/types";

/**
 * The unified history. Rows come from two backends, so each carries its own
 * detail href rather than the table assuming one route.
 */
export function ScanTable({ scans }: { scans: HistoryItem[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-line text-left">
            {["Reference", "Document", "Read by", "Result", "Quality", "Scanned"].map(
              (heading) => (
                <th key={heading} className="eyebrow px-5 py-3 font-semibold">
                  {heading}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {scans.map((scan) => {
            const status = STATUS_COPY[scan.status];
            const spec = DOCUMENT_SPECS[scan.document_type];
            return (
              <tr
                key={`${scan.engine}-${scan.id}`}
                className="border-b border-line-muted last:border-0 hover:bg-bg-muted"
              >
                <td className="px-5 py-3.5">
                  <Link
                    href={scan.detailHref}
                    className="font-mono text-xs font-semibold text-primary hover:underline"
                  >
                    #{scan.id}
                  </Link>
                </td>
                <td className="px-5 py-3.5 text-fg-1">
                  {spec?.label ?? scan.document_type}
                  <span className="ml-2 text-xs text-fg-3">
                    {scan.back_file ? "front + back" : "front only"}
                  </span>
                </td>
                <td className="px-5 py-3.5 text-fg-2">{scan.engine}</td>
                <td className="px-5 py-3.5">
                  <Badge tone={status.tone} dot>
                    {status.label}
                  </Badge>
                </td>
                <td className="px-5 py-3.5">
                  <Badge tone={confidenceTone(scan.overall_confidence)}>
                    {formatConfidence(scan.overall_confidence)}
                  </Badge>
                </td>
                <td className="px-5 py-3.5 text-fg-2">
                  <Timestamp iso={scan.created_at} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
