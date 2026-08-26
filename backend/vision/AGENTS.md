# `vision` — reading documents with a vision-language model

A standalone Django app that reads identity documents with a VLM served on
Modal, alongside (not inside) the classical OCR pipeline in `scans`.

Operational context for the model itself — the prompt contract, cold starts,
auth, cost — is in [`docs/glm-ocr.md`](../../docs/glm-ocr.md). This file is the
module's internal contract.

## Why it is a separate app

`scans` reads a document as *positioned words* and infers fields from geometry:
find a label, take the value beside or below it. That is the right shape for
Tesseract and PaddleOCR and the wrong shape for a VLM, which returns a page as
markdown carrying structure the geometry model has no place to put — explicit
`Label: value` pairs, and an intact MRZ band.

So the reader contract here is deliberately *not* the engine contract:

```
scans.ocr.engines.run(image) -> [{"text", "confidence", "bbox"}, ...]
vision.readers.read_page(image) -> PageRead(markdown, tokens, confidence, latency)
```

Flattening markdown to a line list at the transport layer would discard the
pairing and the MRZ — the two things this module exists to capture. The
conversion happens later, in `extract/fields.py`, once that structure has
already been mined.

## What is reused, and why

Being standalone is about *storage and HTTP surface*, not about rewriting
solved problems. These are imported from `scans`, never copied:

| Reused | Why |
|---|---|
| `ocr.pdf.render_pdf_pages`, `ocr.preprocess.load_and_normalize` | Image handling is identical and already correct |
| `ocr.parsers.parse_fields` and the whole keyword layer | Resolves stacked labels using competing keywords — see below |
| `ocr.merge.merge_field_candidates`, `overall_confidence` | Front-wins-ties and the coverage-weighted score are measured behaviour |
| `ocr.merge.QUALITY_RANK` / `QUALITY_WEIGHT` | One provenance vocabulary across both pipelines |
| `serializers.validate_upload` | Two copies of an allowlist is one too many |
| `models.MatchQuality`, `Scan.DocumentType`, `Scan.Status` | A document type means the same thing whoever read it |

Field **keys** match the classical pipeline exactly, so the frontend renders
either source through one set of document specs. Only provenance differs.

## The picking pipeline

Per page, in this order — the order is load-bearing:

1. `readers/glm.read_page` → raw markdown (stored verbatim on `VisionPage`).
2. `extract/markdown.to_lines` → strip fences, headings, emphasis, table pipes.
   Until emphasis is gone, `**Surname:** OKELLO` matches no pair regex and the
   strongest path silently never fires.
3. `extract/mrz.split` → the zone comes out **first**. A 30-character MRZ
   string is catnip for an unanchored `[A-Z0-9]{6,16}`.
4. `extract/mrz.decode` → TD1/TD3, with check digits.
5. `extract/pairs.extract` → `Label: value` pairs and leftovers.
6. `extract/fields.to_line_records` → ordinal geometry, then the `scans`
   parsers run over it.
7. `extract/fields.merge_sources` → highest quality wins.

## The quality ranking

```
mrz (4)  >  label (3)  >  keyword (2)  >  pattern (1)
```

- **`mrz`** — a value whose ICAO mod-10 check digit passed. The only claim in
  this project backed by arithmetic rather than proximity. Confidence 1.0.
- **`label`** — the model emitted the pair as structure, and the label names a
  field we want.
- **`keyword` / `pattern`** — the classical parsers, unchanged.

Two rules that exist because breaking them is quietly destructive:

**Never emit an MRZ value whose check digit failed.** `mrz` is the top tier; a
value that reaches it on a failed check has laundered a bad read into the most
trusted thing on the screen. `extract/mrz.py` returns those values only from
the `*_valid` branches.

**A digit repair may rescue a read, never manufacture one.** `repair_digits`
only survives if the check digit passes *after* the repair.

## The wake probe

`POST /api/vision/readers/{name}/wake/` exists to overlap the ~30s cold start
with someone choosing files. It doubles as the earliest and cheapest place to
catch a wrong key, so it returns `{woke, key_rejected, message}` rather than a
bare boolean.

`key_rejected` is true **only** when a 401 was actually observed. A probe that
could not connect proves nothing about the credential and leaves it false —
"we could not tell" must not be dressed up as evidence.

## Confidence

A VLM has no per-line confidence the way PP-OCR does. `mean_token_probability`
derives a page-level number from vLLM's logprobs, and every line from that page
carries it. When the server omits logprobs it returns `None` — not zero — so
the caller falls back to `ASSUMED_CONFIDENCE` (0.85) rather than scoring a good
read at nothing. That constant is deliberately not 1.0: we should not claim
certainty we cannot measure, because `overall_confidence()` multiplies it.

## Guardrails

- **The prompt is not to be improved.** `GLM_OCR_PROMPT` exists so the contract
  is greppable. Any wording other than `Text Recognition:` returns an empty
  markdown fence, which reads like a dead endpoint.
- **The key is never logged, stored, or serialized.** `VisionRead` stores an
  endpoint *host*. Catalog `unavailable_reason` strings name settings, never
  values. `test_client.py` asserts both.
- **An auth failure is never retried.** `ReaderUnauthorized` is deliberately
  separate from `ReaderRejected`: a rejected request might succeed with
  different input, a rejected key will fail identically forever, and the wake
  ladder can only spend 48 seconds proving it. Worse, before the proxy was
  fixed that rejection arrived as a dropped connection — indistinguishable from
  a cold start — so a wrong key reported itself as "the endpoint did not wake".
  See [docs/glm-ocr.md](../../docs/glm-ocr.md#why-the-cors-wrapper-checks-the-token-too).
- **Cost is bounded in two places.** `GLM_OCR_MAX_PAGES` caps pages per upload
  (every page is a separate paid GPU request) and `GLM_OCR_MAX_EDGE_PX`
  downscales before encoding (tokens scale with pixels).
- **A failed read is still persisted.** The upload happened and may have cost
  money; the row is how the caller finds out why it failed.

## Testing

Everything runs offline. The seam is `glm.read_page`: `tests/support.py`
stubs it with recorded markdown, which exercises the entire extraction stack
without a GPU, a network, or a key. Transport behaviour is tested separately
against `httpx.MockTransport` with the retry sleeps patched out.

MRZ tests use ICAO 9303's own reference specimens. A decoder tested against an
MRZ this project generated would only prove it agrees with itself.
