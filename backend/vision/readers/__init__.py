"""Vision-language document readers.

A reader takes a normalized RGB PIL image and returns one `PageRead`:

    PageRead(markdown: str, prompt_tokens: int, completion_tokens: int,
             confidence: float | None, latency_ms: int)

This is deliberately *not* the line-list contract used by
`scans.ocr.engines`. A VLM returns a document as prose-with-structure, and
flattening it to positioned words at the transport layer would throw away the
label/value pairing and the MRZ band — the two things this module exists to
capture. The conversion to a line list happens later, in `vision.extract`,
where the discarded structure has already been mined.

Readers are looked up by name and may be *unconfigured*, which is an ordinary
runtime state (no endpoint in the environment), not a bug. The catalog endpoint
reports it and the UI disables the option.
"""
import importlib

GLM = "glm"
OLLAMA = "ollama"

READER_NAMES = [GLM, OLLAMA]

_MODULES = {
    GLM: "vision.readers.glm",
    OLLAMA: "vision.readers.ollama",
}


class ReaderError(RuntimeError):
    """Base for every reader failure the API turns into a response."""


class ReaderUnavailable(ReaderError):
    """The reader exists but is not configured (no endpoint, no key)."""


class ReaderAsleep(ReaderError):
    """The endpoint never woke within the retry budget."""


class ReaderUnauthorized(ReaderError):
    """The endpoint refused our bearer token.

    Kept apart from ReaderRejected because the two need opposite handling: a
    rejected request might succeed with different input, while a rejected key
    will fail identically forever. Retrying it is pure waste, and reporting it
    as "asleep" — which is what a connection drop mid-upload looks like — sends
    whoever is debugging to the wrong place entirely.
    """


class ReaderTimeout(ReaderError):
    """A single request exceeded the configured timeout."""


class ReaderRejected(ReaderError):
    """The server refused the request (4xx) — carries its own message."""


def get_reader(name):
    """Return the module implementing `name`, or raise ReaderUnavailable."""
    if name not in _MODULES:
        raise ReaderUnavailable(
            f"Unknown reader {name!r}. Known readers: {', '.join(READER_NAMES)}."
        )
    return importlib.import_module(_MODULES[name])


def reader_status(name):
    """Return (available: bool, reason: str) without raising.

    `reason` is safe to show a user and never contains the API key.
    """
    try:
        reader = get_reader(name)
    except ReaderUnavailable as exc:
        return False, str(exc)
    return reader.status()


def reader_available(name):
    return reader_status(name)[0]


def available_readers():
    return [name for name in READER_NAMES if reader_available(name)]
