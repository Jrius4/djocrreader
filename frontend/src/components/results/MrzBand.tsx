import { CircleCheck, CircleX } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/Card";
import { cn } from "@/components/ui/cn";
import type { MrzBlock } from "@/lib/types";

const CHECK_LABELS: Array<[keyof MrzBlock["checks"], string]> = [
  ["document_number", "Document number"],
  ["date_of_birth", "Date of birth"],
  ["expiry_date", "Expiry date"],
  ["composite", "Composite"],
];

const FORMAT_LABELS: Record<MrzBlock["format"], string> = {
  td1: "TD1 — identity card",
  td3: "TD3 — passport",
};

/**
 * The machine-readable zone, and whether it adds up.
 *
 * Each check digit is shown separately on purpose: "the document number failed
 * but everything else passed" means two characters were misread, while "the
 * composite failed" means the zone is not internally consistent at all. One
 * combined verdict would flatten that into an unactionable "invalid".
 */
export function MrzBand({ mrz }: { mrz: MrzBlock }) {
  return (
    <Card>
      <CardHeader
        eyebrow="Machine-readable zone"
        title={FORMAT_LABELS[mrz.format]}
        description={
          mrz.is_valid
            ? "Every check digit adds up. Fields read from here are verified, not guessed."
            : "At least one check digit does not add up. Values from the failing parts were not used."
        }
      />
      <div className="space-y-3 p-5">
        <div className="overflow-x-auto rounded-lg bg-bg-sunken p-3">
          {mrz.lines.map((line, index) => (
            <p
              key={index}
              className="whitespace-pre font-mono text-xs tracking-wider text-fg-1"
            >
              {line}
            </p>
          ))}
        </div>

        <ul className="flex flex-wrap gap-x-4 gap-y-2">
          {CHECK_LABELS.map(([key, label]) => {
            const passed = mrz.checks[key];
            return (
              <li
                key={key}
                className={cn(
                  "flex items-center gap-1.5 text-xs",
                  passed ? "text-success" : "text-badge-red-ink",
                )}
              >
                {passed ? (
                  <CircleCheck className="size-3.5" aria-hidden />
                ) : (
                  <CircleX className="size-3.5" aria-hidden />
                )}
                <span>
                  {label} {passed ? "checks out" : "failed"}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </Card>
  );
}
