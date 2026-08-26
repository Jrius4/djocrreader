"""Test doubles for the vision reader.

Every test in this package runs offline. The seam is `read_page` on the reader
module: stubbing it exercises the whole extraction stack — markdown, pairs,
MRZ, field precedence, persistence, serialization — against a recorded model
answer, without a GPU, a network, or a key.
"""
from django.test import override_settings

from vision.readers import glm

from .fixtures.responses import chat_response

# A configuration that makes the reader "available" without pointing anywhere
# real. Tests that stub read_page never open a socket.
CONFIGURED = dict(
    GLM_OCR_URL="https://example--glm-ocr.modal.test",
    GLM_OCR_API_KEY="test-key-not-a-real-secret",
    GLM_OCR_MODEL="glm-ocr",
    GLM_OCR_MAX_PAGES=10,
)


def configured(**overrides):
    """override_settings(...) with the reader configured."""
    settings = dict(CONFIGURED)
    settings.update(overrides)
    return override_settings(**settings)


class StubReader(object):
    """Replaces glm.read_page with canned markdown, one answer per page."""

    def __init__(self, *markdowns):
        self.markdowns = list(markdowns)
        self.calls = 0
        self._original = None

    def read_page(self, image, on_wake=None):
        # The last answer repeats, so a two-sided test needs only one fixture
        # unless it deliberately wants different sides.
        index = min(self.calls, len(self.markdowns) - 1)
        self.calls += 1
        body = chat_response(self.markdowns[index])
        return glm.PageRead(
            markdown=glm._content(body),
            prompt_tokens=glm._usage(body, "prompt_tokens"),
            completion_tokens=glm._usage(body, "completion_tokens"),
            confidence=None,
            latency_ms=42,
        )

    def __enter__(self):
        self._original = glm.read_page
        glm.read_page = self.read_page
        return self

    def __exit__(self, *exc_info):
        glm.read_page = self._original
        return False
