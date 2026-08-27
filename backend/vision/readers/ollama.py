"""The Ollama reader — a local/LAN OpenAI-compatible VLM endpoint.

Ollama serves any vision-language model it has pulled as an OpenAI-compatible
API on port 11434. Unlike the Modal-backed GLM reader, it does not scale to
zero, does not charge per page, and does not require a bearer token — so the
retry ladder is short and the key is optional.

The transport (`client.VisionEndpoint`) and the image/logprobs helpers are
shared with `glm.py`; only the settings, the copy, and the no-key-required
config validation differ.
"""
import time

from django.conf import settings

from . import ReaderUnavailable
from .client import VisionEndpoint, endpoint_host
from .glm import (
    ASSUMED_CONFIDENCE,
    CANONICAL_PROMPT,
    MAX_MODEL_LEN,
    PageRead,
    _content,
    _usage,
    encode_image,
    mean_token_probability,
)

NAME = "ollama"
LABEL = "Ollama"
DESCRIPTION = (
    "A vision-language model served by a local or LAN Ollama instance. "
    "Free to run, no per-page cost, and no cold-start wait."
)
COST_NOTE = "Runs on your own hardware — no per-page charge."


class OllamaConfigError(RuntimeError):
    """A setting is present but self-defeating. Raised at call time, not import."""


def config():
    """Read settings. Only the URL is required; the key is optional.

    Ollama does not enforce authentication by default, so unlike the GLM
    reader a blank key is a valid state — the transport simply omits the
    Authorization header.
    """
    url = (getattr(settings, "OLLAMA_URL", "") or "").strip()
    if not url:
        raise ReaderUnavailable(
            "OLLAMA_URL is not configured. Set it to your Ollama origin "
            "(e.g. http://localhost:11434) in backend/.env."
        )

    max_tokens = int(getattr(settings, "OLLAMA_MAX_TOKENS", 2048))
    if max_tokens >= MAX_MODEL_LEN:
        raise OllamaConfigError(
            "OLLAMA_MAX_TOKENS ({}) must be below the model's context window "
            "({}).".format(max_tokens, MAX_MODEL_LEN)
        )

    prompt = getattr(settings, "OLLAMA_PROMPT", CANONICAL_PROMPT)
    if prompt != CANONICAL_PROMPT:
        import logging
        logging.getLogger(__name__).warning(
            "OLLAMA_PROMPT is %r, not the trained contract %r. If the model is "
            "GLM-OCR, any other wording returns an empty markdown fence.",
            prompt, CANONICAL_PROMPT,
        )

    return {
        "url": url,
        "api_key": (getattr(settings, "OLLAMA_API_KEY", "") or "").strip(),
        "model": getattr(settings, "OLLAMA_MODEL", "glm-ocr"),
        "prompt": prompt,
        "max_tokens": max_tokens,
        "timeout": int(getattr(settings, "OLLAMA_TIMEOUT", 300)),
        "retry_delays": list(
            getattr(settings, "OLLAMA_RETRY_DELAYS", [0, 2, 5])
        ),
        "max_pages": int(getattr(settings, "OLLAMA_MAX_PAGES", 10)),
        "max_edge_px": int(getattr(settings, "OLLAMA_MAX_EDGE_PX", 2000)),
    }


def status():
    """(available, reason) for the catalog. Never raises."""
    try:
        config()
    except (ReaderUnavailable, OllamaConfigError) as exc:
        return False, str(exc)
    return True, ""


def host():
    try:
        return endpoint_host(config()["url"])
    except (ReaderUnavailable, OllamaConfigError):
        return ""


def model_name():
    try:
        return config()["model"]
    except (ReaderUnavailable, OllamaConfigError):
        return ""


def max_pages():
    try:
        return config()["max_pages"]
    except (ReaderUnavailable, OllamaConfigError):
        return int(getattr(settings, "OLLAMA_MAX_PAGES", 10))


def _endpoint(cfg):
    return VisionEndpoint(
        url=cfg["url"],
        api_key=cfg["api_key"],
        model=cfg["model"],
        timeout=cfg["timeout"],
        retry_delays=cfg["retry_delays"],
    )


def wake():
    """Fire the cheapest call that confirms the endpoint is reachable.

    Ollama does not scale to zero, so this is a connectivity and model-name
    check rather than a cold-start boot. Returns the same shape as the GLM
    reader's wake so the UI treats both uniformly.
    """
    cfg = config()
    try:
        _endpoint(cfg).models()
    except Exception:  # noqa: BLE001 - a probe must never propagate
        return {"woke": False, "key_rejected": False, "message": ""}
    return {"woke": True, "key_rejected": False, "message": ""}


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
        "temperature": 0,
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
