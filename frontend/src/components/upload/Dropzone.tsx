"use client";

import { useRef, useState } from "react";
import { FileText, ImageIcon, Upload, X } from "lucide-react";
import { cn } from "@/components/ui/cn";
import {
  ACCEPTED_EXTENSIONS,
  ACCEPTED_MIME,
  MAX_UPLOAD_BYTES,
} from "@/lib/document-specs";
import { formatBytes } from "@/lib/format";

/** Mirrors the backend's validation so obvious rejects never leave the browser. */
export function validateFile(file: File): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!ACCEPTED_EXTENSIONS.includes(extension)) {
    return `${extension ? `.${extension} files` : "That file type"} can't be read. Use ${ACCEPTED_EXTENSIONS.join(", ")}.`;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return `That file is ${formatBytes(file.size)}. The limit is ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  }
  return null;
}

export function Dropzone({
  file,
  onSelect,
  onClear,
  disabled = false,
  error,
  title = "Drop a document here, or click to browse",
  hint,
}: {
  file: File | null;
  onSelect: (file: File) => void;
  onClear: () => void;
  disabled?: boolean;
  error?: string | null;
  title?: string;
  hint?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  function handleFiles(list: FileList | null) {
    const next = list?.[0];
    if (next) onSelect(next);
  }

  if (file) {
    const isPdf = file.name.toLowerCase().endsWith(".pdf");
    return (
      <div
        className={cn(
          "flex items-center gap-3 rounded-lg border bg-paper px-4 py-4",
          error ? "border-danger" : "border-line-strong",
        )}
      >
        {isPdf ? (
          <FileText className="size-8 shrink-0 text-fg-3" aria-hidden />
        ) : (
          <ImageIcon className="size-8 shrink-0 text-fg-3" aria-hidden />
        )}
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-fg-1">{file.name}</p>
          <p className="text-xs text-fg-3">{formatBytes(file.size)}</p>
        </div>
        {!disabled ? (
          <button
            type="button"
            onClick={onClear}
            aria-label="Remove selected file"
            className="rounded-md p-2 text-fg-3 hover:bg-bg-sunken hover:text-fg-1"
          >
            <X className="size-4" aria-hidden />
          </button>
        ) : null}
      </div>
    );
  }

  return (
    <>
      {/* A real button, so the whole thing is keyboard-operable. */}
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          handleFiles(event.dataTransfer.files);
        }}
        className={cn(
          "flex w-full flex-col items-center gap-2.5 rounded-lg border-2 border-dashed px-5 py-8 text-center transition-colors duration-150",
          dragging
            ? "border-primary bg-primary-lightest"
            : error
              ? "border-danger bg-paper"
              : "border-line-strong bg-paper hover:border-primary hover:bg-primary-lightest",
          disabled && "cursor-not-allowed opacity-60",
        )}
      >
        <span
          className={cn(
            "flex size-11 items-center justify-center rounded-full",
            dragging ? "bg-primary text-white" : "bg-bg-sunken text-fg-3",
          )}
        >
          <Upload className="size-5" aria-hidden />
        </span>
        <span className="text-sm font-semibold text-fg-1">{title}</span>
        <span className="text-xs text-fg-3">
          {hint ?? `JPG, PNG, WEBP, BMP, TIFF or PDF · up to ${formatBytes(MAX_UPLOAD_BYTES)}`}
        </span>
      </button>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_MIME}
        className="sr-only"
        tabIndex={-1}
        onChange={(event) => {
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />
    </>
  );
}
