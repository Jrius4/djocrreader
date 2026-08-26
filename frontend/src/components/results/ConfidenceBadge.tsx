import { Badge } from "@/components/ui/Badge";
import { confidenceTone, formatConfidence } from "@/lib/format";

export function ConfidenceBadge({
  confidence,
  label = "confidence",
}: {
  confidence: number | null;
  label?: string;
}) {
  return (
    <Badge tone={confidenceTone(confidence)} dot>
      {formatConfidence(confidence)} {label}
    </Badge>
  );
}
