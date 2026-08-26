import { CloudOff } from "lucide-react";
import { Card } from "./Card";
import { API_BASE_URL } from "@/lib/api";

export function ServiceUnavailable() {
  return (
    <Card className="px-6 py-12 text-center">
      <CloudOff className="mx-auto size-8 text-fg-4" aria-hidden />
      <h1 className="mt-3 text-lg text-fg-1">Can&rsquo;t reach the OCR service</h1>
      <p className="mx-auto mt-2 max-w-md text-sm text-fg-2">
        Nothing is answering at{" "}
        <code className="font-mono text-xs text-fg-1">{API_BASE_URL}</code>.
        Start the backend and reload this page.
      </p>
    </Card>
  );
}
