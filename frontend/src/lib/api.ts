import type {
  DocumentType,
  EngineInfo,
  EngineName,
  Paginated,
  ReadResult,
  ScanDetail,
  ScanListItem,
  VisionReadDetail,
  WakeResult,
} from "./types";

function clean(url: string) {
  return url.replace(/\/$/, "");
}

/**
 * Where the browser reaches the API. Also the right host for any URL that
 * ends up in the DOM (an <img src>), even when rendered on the server.
 */
export const API_BASE_URL = clean(
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8034",
);

/**
 * Where *server-side* rendering reaches the API.
 *
 * Under Docker these differ: inside the frontend container `localhost` is the
 * frontend itself, so server components must call the backend by its compose
 * service name (http://backend:8034) while the browser still uses localhost.
 * Outside Docker they are identical and this falls back to API_BASE_URL.
 */
const SERVER_API_BASE_URL = clean(
  process.env.INTERNAL_API_BASE_URL ?? API_BASE_URL,
);

/** Server components render in Node, where `window` is undefined. */
function baseUrl(): string {
  return typeof window === "undefined" ? SERVER_API_BASE_URL : API_BASE_URL;
}

/**
 * Fallback ceiling for an upload, used only when the catalog has not loaded.
 *
 * The real timeout is per engine and comes from GET /api/engines/: a local
 * engine either answers in seconds or is broken, while a GPU-backed reader can
 * spend most of a minute waking before it starts. One shared 60s cannot serve
 * both — it would abort every cold start as a failure.
 */
export const UPLOAD_TIMEOUT_MS = 60_000;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** DRF per-field errors, e.g. { file: ["Unsupported file type 'txt'."] } */
    readonly fieldErrors?: Record<string, string[]>,
    /**
     * Present on read failures. Both pipelines persist the failed row before
     * answering, so there is always something to point the user at.
     */
    readonly scanId?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const SCANS_ROUTE = "/api/scans/";
export const VISION_ROUTE = "/api/vision/reads/";

/**
 * The backend speaks three different error shapes. Normalize all of them.
 *   400 field errors    { file: ["..."], document_type: ["..."] }
 *   400 / 500 OCR       { error, message, scan_id }
 *   4xx / 5xx vision    { error, message, read_id }
 *   404 / 405 / 415     { detail: "..." }
 */
async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return new ApiError(
      `Request failed (HTTP ${response.status}).`,
      response.status,
    );
  }

  if (typeof body !== "object" || body === null) {
    return new ApiError(`Request failed (HTTP ${response.status}).`, response.status);
  }

  const record = body as Record<string, unknown>;

  if (typeof record.message === "string") {
    // Both pipelines persist the failed row and name it; only the key differs.
    const id =
      typeof record.scan_id === "number"
        ? record.scan_id
        : typeof record.read_id === "number"
          ? record.read_id
          : undefined;
    return new ApiError(record.message, response.status, undefined, id);
  }

  if (typeof record.detail === "string") {
    return new ApiError(record.detail, response.status);
  }

  const fieldErrors: Record<string, string[]> = {};
  for (const [key, value] of Object.entries(record)) {
    if (Array.isArray(value)) fieldErrors[key] = value.map(String);
  }
  const first = Object.values(fieldErrors)[0]?.[0];
  return new ApiError(
    first ?? `Request failed (HTTP ${response.status}).`,
    response.status,
    Object.keys(fieldErrors).length > 0 ? fieldErrors : undefined,
  );
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${baseUrl()}${path}`, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError(
        "The scan took too long and was cancelled. Try a smaller or clearer file.",
        0,
      );
    }
    throw new ApiError(
      `Could not reach the OCR service at ${baseUrl()}. Is the backend running?`,
      0,
    );
  }
  if (!response.ok) throw await toApiError(response);
  return (await response.json()) as T;
}

/**
 * Uploads a document — the front, plus the back when supplied — and returns
 * the finished read.
 *
 * The engine's own `route` decides where this posts, so the two pipelines
 * (classical OCR at /api/scans/, vision readers at /api/vision/reads/) share
 * one call site. Both are single blocking calls: the backend reads inline and
 * returns terminal results with 201. There is no task id and nothing to poll.
 */
export async function uploadDocument(
  file: File,
  documentType: DocumentType,
  options: {
    back?: File | null;
    signal?: AbortSignal;
    engine?: EngineInfo | null;
  } = {},
): Promise<ReadResult> {
  const { back, signal, engine } = options;
  const body = new FormData();
  body.append("file", file);
  if (back) body.append("back_file", back);
  body.append("document_type", documentType);
  // The vision endpoint names its reader; /api/scans/ ignores the field.
  if (engine && engine.route === VISION_ROUTE) body.append("reader", engine.name);

  // Content-Type is deliberately unset: the browser must generate the
  // multipart boundary. Credentials are omitted because the backend sets
  // CORS_ALLOW_CREDENTIALS=False.
  return request<ReadResult>(engine?.route ?? SCANS_ROUTE, {
    method: "POST",
    body,
    signal,
  });
}

/**
 * Every way this deployment can read a document, available or not.
 *
 * Unavailable engines are returned too — "PaddleOCR is not installed here" is
 * more useful to show than silently offering fewer options than the operator
 * configured.
 */
export function listEngines(signal?: AbortSignal): Promise<EngineInfo[]> {
  return request<EngineInfo[]>("/api/engines/", { signal });
}

/**
 * Boot a sleeping GPU reader so the user's upload does not pay for the cold
 * start. Fired the moment an engine is selected, while they are still choosing
 * files.
 *
 * Never rejects: not waking is a slower first read, not an error worth
 * interrupting anyone over. It does, however, return what it found — the probe
 * is the earliest point at which a rejected API key can be reported, and that
 * one *is* worth saying before someone picks two files and waits out an
 * upload that was never going to work.
 */
export async function warmEngine(name: EngineName): Promise<WakeResult | null> {
  try {
    return await request<WakeResult>(`/api/vision/readers/${name}/wake/`, {
      method: "POST",
    });
  } catch {
    return null; // best effort by design
  }
}

export function getVisionRead(
  id: number,
  signal?: AbortSignal,
): Promise<VisionReadDetail> {
  return request<VisionReadDetail>(`/api/vision/reads/${id}/`, { signal });
}

export function listVisionReads(
  page = 1,
  signal?: AbortSignal,
): Promise<Paginated<ScanListItem>> {
  return request<Paginated<ScanListItem>>(`/api/vision/reads/?page=${page}`, {
    signal,
  });
}

export function getScan(id: number, signal?: AbortSignal): Promise<ScanDetail> {
  return request<ScanDetail>(`/api/scans/${id}/`, { signal });
}

export function listScans(
  page = 1,
  signal?: AbortSignal,
): Promise<Paginated<ScanListItem>> {
  return request<Paginated<ScanListItem>>(`/api/scans/?page=${page}`, { signal });
}

/**
 * Re-roots an uploaded file URL onto the configured API host.
 *
 * Defensive on purpose: MEDIA_URL was missing its leading slash until
 * recently, which made DRF emit paths like /api/scans/media/... , and media
 * is not served at all when DEBUG is off.
 */
export function resolveMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const index = url.indexOf("media/");
  if (index === -1) return url.startsWith("http") ? url : null;
  return `${API_BASE_URL}/${url.slice(index)}`;
}
