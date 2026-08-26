"use client";

import { Dropzone } from "./Dropzone";

/** One labelled upload slot — the front or the back of a document. */
export function SideSlot({
  label,
  optional = false,
  description,
  file,
  onSelect,
  onClear,
  disabled,
  error,
}: {
  label: string;
  optional?: boolean;
  description: string;
  file: File | null;
  onSelect: (file: File) => void;
  onClear: () => void;
  disabled?: boolean;
  error?: string | null;
}) {
  return (
    <div>
      <div className="mb-2 flex items-baseline gap-2">
        <span className="eyebrow">{label}</span>
        <span className="text-[11px] font-medium text-fg-4">
          {optional ? "Optional" : "Required"}
        </span>
      </div>
      <Dropzone
        file={file}
        onSelect={onSelect}
        onClear={onClear}
        disabled={disabled}
        error={error}
        title={file ? label : `Add the ${label.toLowerCase()}`}
        hint={description}
      />
    </div>
  );
}
