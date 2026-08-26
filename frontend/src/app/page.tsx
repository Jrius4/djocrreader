import Link from "next/link";
import { ArrowRight, CreditCard, IdCard } from "lucide-react";
import { Card } from "@/components/ui/Card";
import { DOCUMENT_SPEC_LIST } from "@/lib/document-specs";

const ICONS = {
  national_id: IdCard,
  drivers_license: CreditCard,
} as const;

export default function Home() {
  return (
    <div className="space-y-8">
      <div className="max-w-2xl">
        <p className="eyebrow mb-2">Document OCR</p>
        <h1 className="text-3xl text-fg-1">
          Read an ID or a license in one step
        </h1>
        <p className="mt-3 text-fg-2">
          Upload a photo or a PDF. Every field comes back with how it was
          found, so you know which values to trust and which to check.
        </p>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        {DOCUMENT_SPEC_LIST.map((spec) => {
          const Icon = ICONS[spec.type];
          return (
            <Card key={spec.type} className="transition-shadow hover:shadow-raised">
              <Link
                href={`/scan/${spec.slug}`}
                className="flex h-full flex-col gap-4 p-6"
              >
                <span className="flex size-11 items-center justify-center rounded-lg bg-primary-lightest text-primary">
                  <Icon className="size-5" aria-hidden />
                </span>
                <div className="flex-1">
                  <h2 className="text-lg text-fg-1">{spec.label}</h2>
                  <p className="mt-1.5 text-sm text-fg-2">{spec.blurb}</p>
                </div>
                <p className="flex flex-wrap gap-1.5">
                  {spec.fields.map((field) => (
                    <span
                      key={field.key}
                      className="rounded-md border border-line-muted bg-bg-muted px-2 py-1 text-[11px] font-medium text-fg-2"
                    >
                      {field.label}
                    </span>
                  ))}
                </p>
                <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-primary">
                  {spec.cta}
                  <ArrowRight className="size-4" aria-hidden />
                </span>
              </Link>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
