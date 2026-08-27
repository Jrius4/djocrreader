# GLM-OCR on Modal — the deployment for this repo's `vision` module

This directory deploys [Z.ai GLM-OCR](https://huggingface.co/zai-org/GLM-OCR) —
a 0.9B-parameter OCR vision-language model (MIT licence) — to **your own Modal
account** as an OpenAI-compatible API with GPU-memory-snapshot cold starts.

`backend/vision/` is the client. Nothing here is imported by Django; this is the
deploy path only, vendored so the service lives with the project.

| File | What it is |
|---|---|
| `glm_ocr_snapshot.py` | The deployment — GLM-OCR via vLLM, snapshot cold starts |
| `deployment_logging.py` | Redacts bearer values before launch commands or process errors are logged |
| `cors_wrapper.py` | ASGI proxy that adds CORS headers (recent vLLM dropped the flag) and pre-checks the bearer token. Not deployable on its own — it is copied into the image and run inside it |
| `test_cors_wrapper.py` | Tests the wrapper against a vLLM-shaped upstream, offline |

```bash
uv run --with starlette --with httpx python test_cors_wrapper.py
python3 test_deployment_logging.py
```

No secrets are committed. See [`docs/glm-ocr.md`](../../docs/glm-ocr.md) for the
model's behaviour, prompt contract, failure modes, and cost envelope.

## Deploy

```bash
cd infra/glm-ocr
uv sync                 # installs modal into .venv — it is NOT on your PATH
uv run modal setup      # there is no `modal login`; this is the command
uv run modal token info # confirms auth actually took
```

Create the auth secret once. This token is the only thing protecting the
endpoint — generate a fresh one, never reuse another workspace's:

```bash
uv run modal secret create unlimited-ocr-auth API_KEY=$(openssl rand -hex 24)
```

**Save that value.** Modal secrets cannot be read back, and the same value has
to go into `backend/.env` as `GLM_OCR_API_KEY`. If the two ever drift apart the
only remedy is to rotate both — and rotating needs a redeploy, because the key
is baked into the memory snapshot. See [Rotating the
key](../../docs/glm-ocr.md#rotating-the-key-the-snapshot-holds-the-old-one).

Then deploy. First deploy takes 5–8 minutes (builds the vLLM image, downloads
the model, loads it, captures the memory snapshot) and provisions an **A10G GPU
(~$1/hr while warm, scales to zero after 10 minutes idle)**:

```bash
uv run modal deploy glm_ocr_snapshot.py
```

The final lines print your endpoint:

```
Created flash service endpoint for GlmOcrServer =>
    https://<your-workspace>--glm-ocr-glmocrserver.us-east.modal.direct
```

Put that URL and the token into `backend/.env`:

```
GLM_OCR_URL=https://<your-workspace>--glm-ocr-glmocrserver.us-east.modal.direct
GLM_OCR_API_KEY=<the token from `modal secret create`>
```

`GET /api/engines/` will then report `glm` as available, and the engine selector
on the upload form enables it.

## While iterating

`serve` hot-reloads on save and tears the container down on Ctrl-C, so you are
not paying for an idle deploy:

```bash
uv run modal serve glm_ocr_snapshot.py
uv run modal app logs glm-ocr    # tail the container
uv run modal app stop glm-ocr    # shut it down
```

## Config knobs (top of `glm_ocr_snapshot.py`)

| Const | Meaning | Default |
|---|---|---|
| `GPU` | Modal GPU class | `A10G` |
| `MAX_MODEL_LEN` | context window | `32768` |
| `SCALEDOWN_WINDOW` | idle grace before scale-to-zero | `10 * 60` |
| `GPU_MEMORY_UTILIZATION` | VRAM headroom | `0.90` |

Changing any vLLM launch flag invalidates the snapshot; the next cold start
re-captures it (~5 min). That is normal, not a failure.

## Auth

The endpoint is public on the internet; the bearer token is the only thing
protecting it. It comes from the Modal secret `unlimited-ocr-auth`, which vLLM
enforces via `--api-key` and `cors_wrapper.py` pre-checks before forwarding a
request body — see [Why the CORS wrapper checks the token
too](../../docs/glm-ocr.md#why-the-cors-wrapper-checks-the-token-too). Editing
`cors_wrapper.py` requires a redeploy to take effect; it is baked into the
image at build time.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `modal: command not found` | It lives in `.venv`, not on PATH — prefix with `uv run` |
| `Token missing. Could not authenticate client.` | Run `uv run modal setup` |
| Deploy fails inside `pip install -U vllm ... nightly` | Transient nightly-wheel issue; retry |
| `vllm: error: unrecognized arguments` | Someone added `--allowed-cors-origins`; remove it — `cors_wrapper.py` handles CORS |
| Empty ` ```markdown ``` ` result | Wrong prompt. It must be exactly `Text Recognition:` |
| `503` on the first call after idle | Waking from snapshot; the backend's client already retries for ~48s |
| `503` persisting for minutes, or repeated wake timeouts | GPU capacity, not your code. `uv run modal app logs glm-ocr` will say "waiting to be scheduled on a GPU_A10G worker". Nothing to fix; pre-warm `/health` and pass `--wake-timeout 300` |
| `/health` returns 200 but every inference hangs | Someone called `POST /sleep`. Weights are unloaded and `restore()` only runs on a container restore, so a live container stays wedged; it self-heals on the next cold start. The bearer now guards `/sleep` — redeploy if an old wrapper is live |
| `401 Unauthorized` | **Do not rotate first.** Confirm the endpoint is awake (a cold container answers 503, not 401), then check whether it accepts the key in `backend/.env` via `curl -H "Authorization: Bearer $GLM_OCR_API_KEY" $GLM_OCR_URL/v1/models`. A 200 means only the caller is stale — Docker reads `env_file` once at container creation, so `docker compose up -d --force-recreate backend`. Rotate only if the secret is genuinely lost: `./rotate_key.sh` |
| `401` followed by `URLError: Broken pipe` in the logs | An old wrapper without the bearer pre-check — redeploy to pick up the current `cors_wrapper.py` |
| `uv sync` fails building `cbor2` (no Rust compiler) | Intel mac — keep the `cbor2<6` constraint in `pyproject.toml` |
