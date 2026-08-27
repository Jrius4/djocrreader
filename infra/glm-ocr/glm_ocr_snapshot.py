"""Serve Z.ai GLM-OCR on Modal with GPU memory snapshots for fast cold starts.

Same architecture as unlimited_ocr_snapshot.py, swapped to GLM-OCR:
a 0.9B-parameter dedicated OCR vision-language model (MIT license) that reads
the fields Tesseract can't (pattern-obscured ID text, forms, tables).

Architecture
------------
    caller (curl / client.py / opencode)
        │  HTTPS POST /v1/chat/completions  (OpenAI format, bearer token)
        ▼
    @app.server (class with lifecycle hooks)
        ├ @modal.enter(snap=True):  start vLLM → wait ready → warmup → /sleep
        ├ [snapshot taken here — captures CPU + GPU memory with model loaded]
        ├ @modal.enter(snap=False): /wake_up → ready to serve
        └ vLLM subprocess (zai-org/GLM-OCR, bf16, A10G 24GB)

Cold start: ~2 min (first replica, builds + loads) → ~15-30 s (from snapshot).
The 0.9B model leaves almost all of the A10G free for KV cache → huge batch
headroom for high-throughput production use.

IMPORTANT (prompt contract)
---------------------------
GLM-OCR expects the literal prompt "Text Recognition:" — it was trained with
that exact instruction. Other prompts degrade into empty code-fence loops.

Deploy
------
    modal deploy glm_ocr_snapshot.py

Reuse the same auth secret as unlimited-ocr so one key serves both endpoints:

    modal secret create unlimited-ocr-auth API_KEY=<same-token>   # if absent
"""

from __future__ import annotations

import modal

from deployment_logging import format_command, redact_command

# ─── Config ─────────────────────────────────────────────────────────────────
MODEL_ID = "zai-org/GLM-OCR"
SERVED_NAME = "glm-ocr"
# Ordered by preference; Modal takes the first type with a free worker.
#
# A10G is the baseline this was tuned on. The fallbacks exist because A10G
# capacity runs out: "waiting to be scheduled on a GPU_A10G worker" in
# `modal app logs` is a scheduling queue, not an error, and it can leave the
# endpoint unschedulable for a long time -- long enough that a wake looks like
# an auth or code failure to every caller upstream.
#
# EVERY entry must support bfloat16, because --dtype bfloat16 below is fixed
# and applies to whichever card gets scheduled. A10G is sm_86, L40S and L4 are
# sm_89: all Ampere or newer, all fine. T4 (sm_75) must NOT be added here --
# it would need --dtype float16 and would fail on whatever request happened to
# land on it, intermittently and unreproducibly.
#
# Decode speed tracks memory bandwidth: A10G 600 GB/s, L40S 864, L4 300.
# GLM-OCR is 0.9B params (~1.8 GB in bf16) and no entry has less than 24 GB,
# so MAX_MODEL_LEN and GPU_MEMORY_UTILIZATION need no adjustment.
GPU = ["A10G", "L40S", "L4"]
MAX_MODEL_LEN = 32768
GPU_MEMORY_UTILIZATION = 0.90

# Bump this on every key rotation.
#
# `startup()` reads API_KEY and hands it to vLLM as --api-key, and the memory
# snapshot is captured *after* that, so the frozen vLLM process holds the key.
# `restore()` only calls /wake_up; it never relaunches vLLM. Meanwhile Modal
# obsoletes a snapshot only on new code or new configuration -- a secret's
# contents changing is neither. So rotating the secret and redeploying
# unchanged code can reuse the snapshot that still holds the OLD key, and the
# rotation silently does nothing. Changing this constant makes the deploy count
# as new code, which is what forces the key to be re-baked.
DEPLOY_REVISION = "2026-08-27-gpu-fallback"

MINUTES = 60
SCALEDOWN_WINDOW = 10 * MINUTES
STARTUP_TIMEOUT = 20 * MINUTES
VLLM_PORT = 8100   # internal: vLLM behind the CORS wrapper
PUBLIC_PORT = 8000 # what Modal's flash service proxies to

# ─── Container image ────────────────────────────────────────────────────────
# GLM-OCR ("GlmOcrForConditionalGeneration") is brand new: it needs vLLM
# nightly + transformers from git per upstream README. Revisit pinning once
# a stable vLLM release carries the architecture.
glm_ocr_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.9.0-devel-ubuntu22.04",
        add_python="3.12",
    )
    .entrypoint([])
    .apt_install("git")
    .run_commands(
        "pip install -U pip",
        "pip install -U vllm --extra-index-url https://wheels.vllm.ai/nightly",
        "pip install 'git+https://github.com/huggingface/transformers.git'",
        "pip install huggingface_hub[hf_transfer]",
    )
    # CORS wrapper (see cors_wrapper.py — recent vLLM dropped --allowed-cors-origins)
    .add_local_file(
        str(__import__("pathlib").Path(__file__).parent / "cors_wrapper.py"),
        "/root/cors_wrapper.py",
        copy=True,
    )
    .add_local_file(
        str(__import__("pathlib").Path(__file__).parent / "deployment_logging.py"),
        "/root/deployment_logging.py",
        copy=True,
    )
    .env({
        "HF_XET_HIGH_PERFORMANCE": "1",
        "VLLM_SERVER_DEV_MODE": "1",
        "TORCH_CPP_LOG_LEVEL": "FATAL",
    })
)

with glm_ocr_image.imports():
    import requests
    import subprocess
    import time

hf_cache_vol = modal.Volume.from_name("huggingface-cache", create_if_missing=True)
vllm_cache_vol = modal.Volume.from_name("vllm-cache", create_if_missing=True)

app = modal.App("glm-ocr")


# ─── vLLM lifecycle helpers (shared pattern with unlimited_ocr_snapshot) ───
def _check_running(p: subprocess.Popen) -> None:
    if (rc := p.poll()) is not None:
        # CalledProcessError renders cmd in its message. Never let the bearer
        # token hitch a ride into Modal's exception logs.
        raise subprocess.CalledProcessError(rc, cmd=redact_command(p.args))


def _wait_ready(process: subprocess.Popen, timeout: int = 20 * MINUTES, port: int = None) -> None:
    port = port or PUBLIC_PORT
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            _check_running(process)
            requests.get(f"http://127.0.0.1:{port}/health", timeout=5).raise_for_status()
            return
        except (subprocess.CalledProcessError, requests.ConnectionError, requests.HTTPError):
            time.sleep(5)
    raise TimeoutError(f"server on :{port} not ready within {timeout} seconds")


def _warmup(api_key: str) -> None:
    """Dummy OCR request with the CANONICAL prompt so CUDA kernels initialize."""
    import base64

    pixel = base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\x00\x00\x00\x03\x00\x01\x5c\xcd\xff\x69\x00\x00\x00\x00IEND\xaeB`\x82"
    ).decode()
    payload = {
        "model": SERVED_NAME,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{pixel}"}},
            {"type": "text", "text": "Text Recognition:"},
        ]}],
        "max_tokens": 16,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    for _ in range(2):
        requests.post(f"http://127.0.0.1:{VLLM_PORT}/v1/chat/completions",
                      json=payload, headers=headers, timeout=120).raise_for_status()


def _sleep(level: int = 1) -> None:
    requests.post(f"http://127.0.0.1:{VLLM_PORT}/sleep?level={level}", timeout=120).raise_for_status()


def _wake_up() -> None:
    requests.post(f"http://127.0.0.1:{VLLM_PORT}/wake_up", timeout=300).raise_for_status()


@app.server(
    image=glm_ocr_image,
    gpu=GPU,
    scaledown_window=SCALEDOWN_WINDOW,
    startup_timeout=STARTUP_TIMEOUT,
    volumes={
        "/root/.cache/huggingface": hf_cache_vol,
        "/root/.cache/vllm": vllm_cache_vol,
    },
    secrets=[modal.Secret.from_name("unlimited-ocr-auth")],
    enable_memory_snapshot=True,
    experimental_options={"enable_gpu_snapshot": True},
    unauthenticated=True,
)
class GlmOcrServer:
    """vLLM-served GLM-OCR with snapshot-accelerated cold starts."""

    @modal.enter(snap=True)
    def startup(self) -> None:
        import os

        # Logged so `modal app logs` can prove which revision baked the key
        # currently being enforced -- the one thing a 401 cannot tell you.
        print("deploy revision:", DEPLOY_REVISION)

        api_key = os.environ.get("API_KEY", "")
        cmd = [
            "vllm", "serve", MODEL_ID,
            "--served-model-name", SERVED_NAME,
            "--host", "127.0.0.1",
            "--port", str(VLLM_PORT),
            "--trust-remote-code",
            "--dtype", "bfloat16",
            "--max-model-len", str(MAX_MODEL_LEN),
            "--gpu-memory-utilization", str(GPU_MEMORY_UTILIZATION),
            "--enforce-eager",
            "--enable-sleep-mode",
        ]
        if api_key:
            cmd += ["--api-key", api_key]

        print("launching:", format_command(cmd))
        self.process = subprocess.Popen(cmd)
        _wait_ready(self.process, port=VLLM_PORT)
        print("vLLM ready on internal port, starting CORS wrapper...")

        self.wrapper = subprocess.Popen([
            "uvicorn", "cors_wrapper:app",
            "--host", "0.0.0.0", "--port", str(PUBLIC_PORT),
            "--log-level", "warning",
        ], cwd="/root")
        _wait_ready(self.wrapper, port=PUBLIC_PORT)
        print("wrapper up on public port, warming up...")
        _warmup(api_key)
        print("warmup done, sleeping for snapshot...")
        _sleep(level=1)

    @modal.enter(snap=False)
    def restore(self) -> None:
        print("restored from snapshot, waking vLLM...")
        _wake_up()
        print("vLLM awake, ready to serve")

    @modal.exit()
    def stop(self) -> None:
        self.process.terminate()
