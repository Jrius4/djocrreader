import { Badge } from "@/components/ui/Badge";
import { MATCH_COPY, matchKey } from "@/lib/format";
import type { MatchQuality } from "@/lib/types";

/**
 * The most useful signal on the page. A `pattern` match means no label was
 * found and a bare regex swept the document — for ID and license numbers that
 * regex is [A-Z0-9]{6,16}, which will match a word like REPUBLIC.
 */
export function MatchQualityBadge({ quality }: { quality: MatchQuality }) {
  const copy = MATCH_COPY[matchKey(quality)];
  return (
    <Badge tone={copy.tone} title={copy.explanation}>
      {copy.label}
    </Badge>
  );
}
