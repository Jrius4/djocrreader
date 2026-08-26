"""The GLM-OCR reader.

Owns three things: the settings that configure the endpoint, the *immutable*
prompt contract, and the per-page call.

See docs/glm-ocr.md. The one rule worth restating here: GLM-OCR was trained on
the literal instruction "Text Recognition:". Any other wording returns an empty
markdown fence, which looks exactly like a broken deployment. GLM_OCR_PROMPT is
a setting so the contract is greppable, not so it can be improved.
"""
import base64
import io
import logging
import math
import time

from django.conf import settings

from . import ReaderUnauthorized, ReaderUnavailable
from .client import VisionEndpoint, endpoint_host

logger = logging.getLogger(__name__)

NAME = "glm"
LABEL = "GLM-OCR"
DESCRIPTION = (
    "Vision-language model on a GPU. Reads labels printed over security "
    "patterns and decodes the machine-readable zone."
)
COST_NOTE = "GPU-backed — every page is a paid request. First read after idle takes ~30s."

# The prompt the model was trained on. Changing this yields empty output.
CANONICAL_PROMPT = "Text Recognition:"

# vLLM serves the model with --max-model-len 32768. max_tokens has to leave
# room for the image prompt inside that window, or the server returns 400.
MAX_MODEL_LEN = 32768

# Used when the server returns no logprobs. Deliberately not 1.0: we have no
# per-character evidence from a VLM the way PP-OCR gives one per line, and
# claiming certainty we cannot measure would poison overall_confidence().
ASSUMED_CONFIDENCE = 0.85


class GlmConfigError(RuntimeError):
    """A setting is present but self-defeating. Raised at call time, not import."""


class PageRead(object):
    """One page's raw result. The transport's whole output."""

    def __init__(self, markdown, prompt_tokens=0, completion_tokens=0,
                 confidence=None, latency_ms=0):
        self.markdown = markdown
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.confidence = confidence
        self.latency_ms = latency_ms


def config():
    """Read settings, validating the two documented footguns.

    Both checks exist because the failure they prevent is silent-ish: a 400
    about token budget reads like a malformed request, and a tweaked prompt
    reads like a dead endpoint.
    """
    url = (getattr(settings, "GLM_OCR_URL", "") or "").strip()
    key = (getattr(settings, "GLM_OCR_API_KEY", "") or "").strip()
    if not url:
        raise ReaderUnavailable(
            "GLM_OCR_URL is not configured. Deploy infra/glm-ocr and set it in "
            "backend/.env."
        )
    if not key:
        raise ReaderUnavailable(
            "GLM_OCR_API_KEY is not configured. It is the Modal secret's "
            "API_KEY; set it in backend/.env."
        )

    max_tokens = int(getattr(settings, "GLM_OCR_MAX_TOKENS", 8192))
    if max_tokens >= MAX_MODEL_LEN:
        raise GlmConfigError(
            "GLM_OCR_MAX_TOKENS ({}) must be below the model's context window "
            "({}); the image prompt needs the remaining room or vLLM returns "
            "400.".format(max_tokens, MAX_MODEL_LEN)
        )

    prompt = getattr(settings, "GLM_OCR_PROMPT", CANONICAL_PROMPT)
    if prompt != CANONICAL_PROMPT:
        logger.warning(
            "GLM_OCR_PROMPT is %r, not the trained contract %r. GLM-OCR "
            "returns an empty markdown fence for any other instruction.",
            prompt, CANONICAL_PROMPT,
        )

    return {
        "url": url,
        "api_key": key,
        "model": getattr(settings, "GLM_OCR_MODEL", "glm-ocr"),
        "prompt": prompt,
        "max_tokens": max_tokens,
        "timeout": int(getattr(settings, "GLM_OCR_TIMEOUT", 300)),
        "retry_delays": list(getattr(settings, "GLM_OCR_RETRY_DELAYS", [0, 8, 15, 25])),
        "max_pages": int(getattr(settings, "GLM_OCR_MAX_PAGES", 10)),
        "max_edge_px": int(getattr(settings, "GLM_OCR_MAX_EDGE_PX", 2000)),
    }


def status():
    """(available, reason) for the catalog. Never raises, never leaks the key."""
    try:
        config()
    except (ReaderUnavailable, GlmConfigError) as exc:
        return False, str(exc)
    return True, ""


def host():
    """The configured endpoint's host, or "" — safe to store and to log."""
    try:
        return endpoint_host(config()["url"])
    except (ReaderUnavailable, GlmConfigError):
        return ""


def model_name():
    try:
        return config()["model"]
    except (ReaderUnavailable, GlmConfigError):
        return ""


def max_pages():
    try:
        return config()["max_pages"]
    except (ReaderUnavailable, GlmConfigError):
        return int(getattr(settings, "GLM_OCR_MAX_PAGES", 10))


def _endpoint(cfg):
    return VisionEndpoint(
        url=cfg["url"],
        api_key=cfg["api_key"],
        model=cfg["model"],
        timeout=cfg["timeout"],
        retry_delays=cfg["retry_delays"],
    )


def wake():
    """Fire the cheapest call that boots the container.

    Called from the UI the moment a user picks this engine, so the ~30s cold
    start overlaps with them choosing files instead of with their upload.

    Returns {"woke", "key_rejected", "message"}. The distinction matters: a
    probe that fails because the container is still booting is normal and
    resolves itself, while one that fails because the key is wrong will fail
    forever — and is worth saying now, rather than after someone has picked two
    files and waited out an upload.

    `key_rejected` is True only when a 401 was actually seen. Anything else
    leaves it False, because "we could not tell" is not evidence of a problem.
    """
    cfg = config()
    try:
        _endpoint(cfg).models()
    except ReaderUnauthorized as exc:
        logger.warning("wake probe for %s was refused: the API key was rejected",
                       endpoint_host(cfg["url"]))
        return {"woke": False, "key_rejected": True, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - a probe must never propagate
        logger.info("wake probe for %s did not complete: %s",
                    endpoint_host(cfg["url"]), type(exc).__name__)
        return {"woke": False, "key_rejected": False, "message": ""}
    return {"woke": True, "key_rejected": False, "message": ""}


def encode_image(image, max_edge_px):
    """PNG data URL for a PIL image, downscaled so requests stay bounded.

    An unbounded upload would be both a slow request and a real cost: token
    count scales with pixels, and every page is a paid GPU call.
    """
    prepared = image.convert("RGB")
    longest = max(prepared.size)
    if max_edge_px and longest > max_edge_px:
        scale = float(max_edge_px) / longest
        prepared = prepared.resize(
            (max(1, int(prepared.width * scale)), max(1, int(prepared.height * scale)))
        )
    buffer = io.BytesIO()
    prepared.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return "data:image/png;base64," + encoded


def read_page(image, on_wake=None):
    """Send one normalized PIL image to the model. Returns a PageRead."""
    cfg = config()
    payload = {
        "model": cfg["model"],
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": encode_image(image, cfg["max_edge_px"])}},
                {"type": "text", "text": cfg["prompt"]},
            ],
        }],
        "max_tokens": cfg["max_tokens"],
        # OCR is a transcription task; sampling only invents characters.
        "temperature": 0,
        # vLLM returns per-token logprobs when asked, which is the only real
        # confidence signal available from a VLM.
        "logprobs": True,
    }

    started = time.monotonic()
    body = _endpoint(cfg).chat(payload, on_wake=on_wake)
    latency_ms = int((time.monotonic() - started) * 1000)

    return PageRead(
        markdown=_content(body),
        prompt_tokens=_usage(body, "prompt_tokens"),
        completion_tokens=_usage(body, "completion_tokens"),
        confidence=mean_token_probability(body),
        latency_ms=latency_ms,
    )


def _content(body):
    try:
        return body["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        return ""


def _usage(body, key):
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return 0
    try:
        return int(usage.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def mean_token_probability(body):
    """Page-level confidence: the mean linear probability of the emitted tokens.

    This is a property of the whole response, not of any one field — a VLM does
    not tell us which tokens produced which value. It is used as the baseline
    confidence for every line read from that page; MRZ values that pass their
    check digits override it with hard evidence instead.

    Returns None when the server omitted logprobs, so the caller can fall back
    to ASSUMED_CONFIDENCE rather than silently scoring the page at zero.
    """
    try:
        entries = body["choices"][0]["logprobs"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if not entries:
        return None

    probabilities = []
    for entry in entries:
        value = entry.get("logprob") if isinstance(entry, dict) else None
        if value is None:
            continue
        try:
            probabilities.append(math.exp(float(value)))
        except (TypeError, ValueError, OverflowError):
            continue

    if not probabilities:
        return None
    mean = sum(probabilities) / len(probabilities)
    return max(0.0, min(1.0, mean))
