import type { ReactNode } from "react";
import { cn } from "./cn";

/** Otto card: white, 1px #D1D5DB, 8px radius, 1px 1px 5px shadow. */
export function Card({
  children,
  className,
  as: Tag = "div",
}: {
  children: ReactNode;
  className?: string;
  as?: "div" | "section" | "article" | "li";
}) {
  return (
    <Tag
      className={cn(
        "rounded-lg border border-line-strong bg-paper shadow-card",
        className,
      )}
    >
      {children}
    </Tag>
  );
}

export function CardHeader({
  title,
  eyebrow,
  action,
  description,
}: {
  title: ReactNode;
  eyebrow?: string;
  action?: ReactNode;
  description?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
      <div className="min-w-0">
        {eyebrow ? <p className="eyebrow mb-1">{eyebrow}</p> : null}
        <h2 className="text-base leading-tight text-fg-1">{title}</h2>
        {description ? (
          <p className="mt-1 text-sm text-fg-2">{description}</p>
        ) : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
