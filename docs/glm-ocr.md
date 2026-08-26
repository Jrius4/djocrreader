# GLM-OCR — what it is, how it fails, and how this repo uses it

Operational context for the vision-language OCR model behind `backend/vision/`.
Everything here was learned by running the thing; it is not restatable from the
model card. If you are about to change the prompt, the retry policy, or
`max_tokens`, read this first.

## What the model is

[Z.ai GLM-OCR](https://huggingface.co/zai-org/GLM-OCR) is a **0.9B-parameter
dedicated OCR vision-language model** (MIT licence). It is not a general
chat-with-images model and not a layout-analysis model — it reads a page and
emits its text as markdown.

The reason it exists in this project: our classical pipeline
(`backend/scans/ocr/`) needs a *readable label* next to every value. On real ID
cards the labels are printed over security patterns, so Tesseract misses them
and the parser falls back to `[A-Z0-9]{6,16}` sweeping the whole document — a
regex that will happily return `REPUBLIC` as an ID number. GLM-OCR reads that
text, and it returns structure (`Surname: OKELLO`, an intact MRZ band) instead
of a bag of positioned words.

It is served on [Modal](https://modal.com) behind vLLM as an
**OpenAI-compatible API**: `POST /v1/chat/completions` with a bearer token.
See [`infra/glm-ocr/`](../infra/glm-ocr/) for the deployment.

## The prompt contract — read this one twice

The model was trained on the **literal instruction** `Text Recognition:`.

```json
{"role": "user", "content": [
  {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}},
  {"type": "text", "text": "Text Recognition:"}
]}
```

Any other instruction — "extract the fields", "read this ID", even
"Text recognition:" with different casing — degrades into an empty
` ```markdown ` code fence. This is the single most common failure, and it looks
like a broken deployment rather than a bad prompt.

`GLM_OCR_PROMPT` exists as a setting so the contract is visible and greppable,
**not** as an invitation to improve it. The backend logs a warning when it is
changed from the default. Field extraction is our job, downstream of the raw
read — see `backend/vision/extract/`.

## Cold starts, and why the client retries connection errors

The Modal app **scales to zero after ~10 minutes idle**. Waking it restores a
GPU memory snapshot with the model already in VRAM, which takes ~15–30 seconds
(versus ~3 minutes to reload weights).

The part that surprises clients: while the container boots, Modal's flash proxy
**resets the connection** rather than returning a status code. In Python that
surfaces as `httpx.ConnectError` / `ReadError`, not as a 503. A client that only
retries non-2xx responses will report "could not reach the endpoint" on every
first call after an idle period.

`backend/vision/readers/client.py` therefore retries on delays
`[0, 8, 15, 25]` seconds for **both** transport-level failures and
`502 / 503 / 504` — roughly 48 seconds of patience, ported from the retry loop
in the original package's browser bench. The frontend hides most of this by
firing `POST /api/vision/readers/glm/wake/` the moment a user selects the
engine, so the GPU boots while they are still choosing files.

## Auth

The Modal proxy is deployed `unauthenticated=True`; **vLLM's `--api-key` is what
enforces the bearer token**, and that token comes from the Modal secret
`unlimited-ocr-auth`. So the endpoint is public on the internet and the token is
the only thing protecting it. Treat it like a password:

- It lives in `backend/.env` as `GLM_OCR_API_KEY`, which is gitignored.
- It is never logged. The backend logs the endpoint *host* only, and
  `VisionRead.endpoint_host` stores a host, never a URL with credentials.
- The catalog endpoint's `unavailable_reason` strings never quote it.
- Rotate with `modal secret create unlimited-ocr-auth API_KEY=... --force`,
  then **redeploy** — see the trap below.

### Rotating the key: the snapshot holds the old one

Changing the secret alone is not enough, and the failure is silent.

`glm_ocr_snapshot.py` reads `API_KEY` in `@modal.enter(snap=True)` and passes it
to vLLM as `--api-key`. The memory snapshot is captured *after* that, so the
running vLLM process — key and all — is what gets frozen. On a cold start
`@modal.enter(snap=False)` only calls `/wake_up`; it never relaunches vLLM. The
old key stays live.

Modal's own rule is that "redeploying your Function with new configuration or
new code" is what makes previous snapshots obsolete. A secret's *contents*
changing is not code. So rotating means:

```bash
uv run modal secret create unlimited-ocr-auth API_KEY=<new> --force
uv run modal deploy glm_ocr_snapshot.py     # invalidates the snapshot, rebakes the key
```

and putting the same value in `backend/.env` as `GLM_OCR_API_KEY`.

Modal secrets cannot be read back, so if the key was never saved anywhere,
rotating is the only way to get the two sides matching again.

### Why the CORS wrapper checks the token too

vLLM's `--api-key` middleware rejects on the request *headers*, before it reads
the body. An OCR request body is a multi-megabyte base64 image, so the proxy is
still writing when vLLM answers 401 and closes the socket. The write fails with
`EPIPE`, `urllib` raises `URLError` rather than `HTTPError`, and the caller sees
a dropped connection instead of "401 Unauthorized":

```
INFO: 127.0.0.1 - "POST /v1/chat/completions HTTP/1.1" 401 Unauthorized
ERROR: Exception in ASGI application
urllib.error.URLError: <urlopen error [Errno 32] Broken pipe>
```

That misreports badly. A dropped connection is exactly what a scale-to-zero
cold start looks like, so the client retries for another ~48 seconds against a
key that will never work, and then reports "the endpoint did not wake" — which
sends whoever is debugging to Modal instead of to their `.env`.

So `cors_wrapper.py` checks the bearer itself, **before** forwarding the body,
mirroring vLLM's rule exactly: OPTIONS exempt, only `/v1` paths guarded, and
the header must equal `Bearer <key>` verbatim. Mirroring matters in both
directions — stricter and it would refuse calls the server would have served;
more lenient (accepting a lowercase `bearer`, say) and it would forward a
request vLLM then rejects, reopening the same broken pipe.

vLLM's `--api-key` remains the real enforcement. The proxy only short-circuits
the rejection it was going to make anyway.

## Cost envelope

An A10G is roughly **$1/hour while warm** and scales to zero when idle. The 0.9B
model leaves most of the 24 GB card free for KV cache, so batches are large and
throughput is high: ~100k pages/month lands around **$25–45/month**, well under
half a cent per page. Snapshot storage is ~$1/month.

The thing to keep in view: **every page is a paid GPU request**. A 200-page PDF
is 200 requests. That is why `GLM_OCR_MAX_PAGES` (default 10) exists and why the
backend downscales images to `GLM_OCR_MAX_EDGE_PX` before encoding — an
unbounded upload would otherwise be a cost incident, not just a slow request.

## Known footguns

| Symptom | Cause and fix |
|---|---|
| Empty ` ```markdown ``` ` block | Wrong prompt. It must be exactly `Text Recognition:` |
| `400` from vLLM about token budget | `max_tokens` must stay **below** `max_model_len` (8192 vs 32768). The image prompt needs the remaining room |
| "Could not reach the endpoint" on the first call after a quiet period | Cold start resetting the socket — retry transport errors, not just statuses |
| `vllm: error: unrecognized arguments` in the deploy log | Someone passed `--allowed-cors-origins`. Recent vLLM dropped it; `cors_wrapper.py` handles CORS |
| `404` / wrong model | The served model name is `glm-ocr`. `unlimited-ocr` is a *different* app (Baidu 3B) from the same original package |
| `401 Unauthorized`, or a 503 `reader_unauthorized` from the app | Modal cannot reveal the saved secret value. Rotate `API_KEY` in `unlimited-ocr-auth` and `GLM_OCR_API_KEY` to the same new value, redeploy so the snapshot receives it, and confirm `GLM_OCR_URL` points at that deployment |
| `401` in the container log *followed by* `URLError: Broken pipe` | An old `cors_wrapper.py` without the bearer pre-check. Redeploy: `modal deploy glm_ocr_snapshot.py` |
| `cors_wrapper: bearer pre-check DISABLED` at startup | The wrapper did not inherit `API_KEY`. The secret is not attached, or the wrapper subprocess was given a stripped environment |
| Snapshot "not created" on the first deploy | Normal — the model download and load happen before the snapshot is captured |

## How this repo consumes it

`backend/vision/` is a standalone Django app, separate from `backend/scans/`:

```
upload ──> vision/pipeline.py
             ├─ scans.ocr.pdf.render_pdf_pages      (reused)
             ├─ scans.ocr.preprocess                (reused)
             ├─ readers/glm.py ──> readers/client.py ──> Modal endpoint
             └─ extract/  markdown -> pairs + MRZ -> fields
                          precedence: mrz > label > keyword > pattern
```

Field *keys* are identical to the classical pipeline's
(`full_name`, `id_number`, …), so the frontend's `DOCUMENT_SPECS` and
`ResultPanel` render either source. What differs is provenance: a GLM read can
report `matched_by: "mrz"` — a value whose ICAO check digit validates — which is
a materially stronger claim than anything the keyword parsers can make.

See [`backend/vision/AGENTS.md`](../backend/vision/AGENTS.md) for the module's
own internal contract.
