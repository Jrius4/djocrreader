---
name: glm-ocr-ops
description: Diagnose and fix GLM-OCR endpoint failures - 401 "Invalid or missing bearer token", "rejected this deployment's API key", the key-rejected banner in the upload UI, wake/cold-start timeouts, and Modal secret rotation for the glm-ocr app. Use before rotating any key or redeploying infra/glm-ocr.
---

# GLM-OCR operations runbook

The GLM-OCR endpoint is a vLLM server on Modal (`app = modal.App("glm-ocr")`,
class `GlmOcrServer`, `infra/glm-ocr/glm_ocr_snapshot.py`). It is deployed
`unauthenticated=True`, so a bearer token is the **only** thing protecting it.

Modal CLI is **not on PATH** — it lives in `infra/glm-ocr/.venv`. Always prefix `uv run`.

## Diagnose before you change anything

A 401 has three distinct causes with three different fixes. Do not rotate a key
until you know which one you have. **Rotating first is the most common mistake**
and it is destructive: the old value is unrecoverable.

### Step 1 — the endpoint may just be cold, not unauthorized

`GET /health` (unauthenticated by design) and `GET /v1/models` both return **503**
when the container has scaled to zero. 503 is not an auth failure. Wake it first:

```bash
curl -sS --retry 30 --retry-delay 10 --retry-all-errors --max-time 120 \
  -o /dev/null -w 'health=%{http_code}\n' "$GLM_OCR_URL/health"
```

Only once `/health` is 200 does a 401 mean anything.

### Step 2 — is the key wrong, or is no key being sent?

Compare the two, in this order:

```bash
# Does the endpoint accept the key in backend/.env?
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $KEY" "$GLM_OCR_URL/v1/models"     # want 200

# Control: what does NO bearer look like?
curl -sS "$GLM_OCR_URL/v1/models"                              # 401 + the message below
```

A request with **no bearer at all** produces exactly this, from `cors_wrapper.py`:

> Invalid or missing bearer token. Send 'Authorization: Bearer <API_KEY>' using
> the key from the Modal secret this app was deployed with.

If step 2's first call returns **200**, the key is fine and the deployment is
fine. The caller is the problem — go to step 3. Do **not** rotate.

### Step 3 — find the caller that is sending a stale or missing key

Check every place the key is cached, not just the file:

| Caller | How it gets the key | Trap |
|---|---|---|
| Docker backend | `docker-compose.yml` → `env_file: ./backend/.env` | **Read once at container creation.** Editing `backend/.env` does nothing until the container is recreated. |
| Local `runserver` | `python-dotenv` in `config/settings.py` | Read at process start; restart the server. |
| Ad-hoc curl from `infra/glm-ocr` | `infra/glm-ocr/.env` | That file historically **omits `GLM_OCR_API_KEY`** → no bearer → this exact 401. |

Fingerprint each side rather than printing secrets:

```bash
# What the running container actually holds
docker compose exec -T backend python -c "
import hashlib, os; k=os.environ.get('GLM_OCR_API_KEY','')
print('len=%d sha256=%s' % (len(k), hashlib.sha256(k.encode()).hexdigest()[:12]) if k else 'UNSET')"

# What backend/.env holds
KEY=$(awk -F= '/^GLM_OCR_API_KEY=/{sub(/^GLM_OCR_API_KEY=/,""); print}' backend/.env | tr -d '"'"'"' \r\n')
printf 'len=%s sha256=%s\n' "${#KEY}" "$(printf '%s' "$KEY" | shasum -a 256 | cut -c1-12)"
```

Different fingerprints → stale caller. Fix:

```bash
docker compose up -d --force-recreate backend
```

### Step 4 — fingerprint the Modal secret (only if still unexplained)

`modal secret list` shows names, never values. To compare without exposing the
value, run a throwaway CPU function that prints only a hash:

```python
import modal
app = modal.App("glm-ocr-key-fingerprint")

@app.function(secrets=[modal.Secret.from_name("unlimited-ocr-auth")])
def fingerprint() -> str:
    import hashlib, os
    k = os.environ.get("API_KEY", "")
    return f"len={len(k)} sha256={hashlib.sha256(k.encode()).hexdigest()[:12]}" if k else "ABSENT"

@app.local_entrypoint()
def main() -> None:
    print("deployed secret:", fingerprint.remote())
```

`uv run modal run <that file>`. Costs seconds of CPU. Never print the value.

Also compare timestamps: `uv run modal secret list` against
`uv run modal app history glm-ocr`. **A secret updated *after* the last deploy is
the snapshot trap** (below). A secret older than every deploy is not.

## Rotation — last resort, and the snapshot trap

Only rotate when the secret genuinely disagrees with every caller and the value
is lost. Then:

```bash
NEW_KEY=$(openssl rand -hex 24)
cd infra/glm-ocr
uv run modal secret create unlimited-ocr-auth API_KEY="$NEW_KEY" --force
# same value into: backend/.env, infra/glm-ocr/.env, and any consuming repo's .env
uv run modal deploy glm_ocr_snapshot.py
docker compose up -d --force-recreate backend    # <-- do not forget this
```

**Why the redeploy is mandatory, and why it can silently fail.**
`startup()` (`@modal.enter(snap=True)`) reads `API_KEY` and passes it to vLLM as
`--api-key`. The memory snapshot is captured *after* that, so the frozen vLLM
process holds the key. `restore()` (`@modal.enter(snap=False)`) only calls
`/wake_up` — it never relaunches vLLM. So the old key stays live.

And Modal only obsoletes a snapshot on **new code or new configuration**
(`references/guide/memory-snapshots.md`). A secret's *contents* changing is
neither. A `modal deploy` of byte-identical code can therefore reuse the old
snapshot and leave the 401 in place. Bump `DEPLOY_REVISION` in
`glm_ocr_snapshot.py` as part of every rotation so the deploy provably counts as
new code.

## Other known failure modes

| Symptom | Cause |
|---|---|
| `/health` 200 but every inference hangs to timeout | Someone called `POST /sleep`. Weights are unloaded; `restore()` only runs on a *container* restore, so a live container stays wedged. It self-heals on the next cold start. |
| Empty ` ```markdown ``` ` result | Wrong prompt. Must be exactly `Text Recognition:` — GLM-OCR was trained on that literal string. |
| `GLM did not become ready within 90s` | Plain cold start. Pre-warm `/health`, or pass `--wake-timeout 300`. |
| `404` instead of `401` | `GLM_OCR_MODEL` is `unlimited-ocr` (a different app) rather than `glm-ocr`. |
| vLLM answers 400 on every read | `GLM_OCR_MAX_TOKENS >= 32768` (`MAX_MODEL_LEN`). |

## Verification ladder — cheapest first

```bash
# 1. offline, free (222 tests)
cd backend && source venv/bin/activate && python manage.py test scans vision

# 2. local pipeline only, free: OpenCV + Tesseract + PDF
docker compose exec -T backend python manage.py verify_ocr_stack

# 3. live end-to-end, BILLABLE. Pre-warm /health first or raise the timeout.
docker compose exec -T backend python manage.py verify_ocr_stack \
    --live-glm --runs 3 --wake-timeout 300

# 4. the API call the UI banner comes from
curl -sS -X POST http://127.0.0.1:8034/api/vision/readers/glm/wake/
# want {"woke":true,"key_rejected":false}
```

## Do not

- Rotate before completing steps 1–4. The old value cannot be recovered.
- Print or log an API key. `deployment_logging.redact_command()` exists for this;
  `client.py::_auth_error_message` redacts the key out of reflected upstream bodies.
- Assert OCR content against `raw_ocr_text`. That field is *derived* — built from
  field extraction's label/value line records — so standalone title lines are
  dropped from it. Use `raw_markdown[*].markdown` for anything verbatim.
