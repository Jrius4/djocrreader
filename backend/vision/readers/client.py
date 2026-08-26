"""HTTP transport for OpenAI-compatible vision endpoints served on Modal.

The only non-obvious part is the retry policy, and it is not optional.

The Modal app scales to zero after ~10 minutes idle. While the container is
waking, Modal's flash proxy **resets the connection** instead of returning a
status code, so a sleeping endpoint surfaces as httpx.ConnectError, not as a
503. A client that retries only on bad statuses reports "could not reach the
endpoint" on every first call after a quiet period. We therefore retry on both,
across a ~48 second budget — the same ladder the original package's browser
bench uses.

Nothing here ever logs the API key. Callers get the endpoint host at most.
"""
import logging
import time
from urllib.parse import urlsplit

import httpx

from . import ReaderAsleep, ReaderRejected, ReaderTimeout

logger = logging.getLogger(__name__)

# Statuses a waking or overloaded container returns. Everything else is a real
# answer and must not be retried — retrying a 400 just burns the timeout.
WAKE_STATUSES = {502, 503, 504}


def endpoint_host(url):
    """The host of `url`, for logs and storage. Never carries credentials."""
    return urlsplit(url).netloc or ""


class VisionEndpoint:
    """One configured endpoint. Instantiated per request; holds no state."""

    def __init__(self, url, api_key, model, timeout, retry_delays, connect_timeout=10):
        self.url = url.rstrip("/")
        self._api_key = api_key
        self.model = model
        self.timeout = timeout
        self.retry_delays = list(retry_delays)
        self.connect_timeout = connect_timeout

    @property
    def host(self):
        return endpoint_host(self.url)

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = "Bearer " + self._api_key
        return headers

    def _timeouts(self):
        # Connect fails fast (a sleeping container refuses immediately); reading
        # a dense page legitimately takes minutes.
        return httpx.Timeout(self.timeout, connect=self.connect_timeout)

    def chat(self, payload, on_wake=None):
        """POST /v1/chat/completions, waking the endpoint if it is asleep.

        `on_wake(attempt, total)` is called before each retry so callers can
        report progress. Returns the decoded JSON body.
        """
        return self._post("/v1/chat/completions", payload, on_wake=on_wake)

    def models(self, timeout=None):
        """GET /v1/models — the cheapest call that proves the endpoint is up.

        Used for the readiness probe and for the fire-and-forget wake call, so
        it deliberately does *not* retry: the caller wants a fast answer, not
        48 seconds of patience.
        """
        with httpx.Client(timeout=timeout or self.connect_timeout) as client:
            response = client.get(self.url + "/v1/models", headers=self._headers())
            response.raise_for_status()
            return response.json()

    def _post(self, path, payload, on_wake=None):
        attempts = len(self.retry_delays)
        last_error = None

        with httpx.Client(timeout=self._timeouts()) as client:
            for attempt, delay in enumerate(self.retry_delays):
                if delay:
                    if on_wake is not None:
                        on_wake(attempt + 1, attempts)
                    logger.info(
                        "vision endpoint %s appears asleep; retrying in %ss "
                        "(attempt %s/%s)",
                        self.host, delay, attempt + 1, attempts,
                    )
                    time.sleep(delay)

                try:
                    response = client.post(
                        self.url + path, headers=self._headers(), json=payload
                    )
                except httpx.TimeoutException as exc:
                    # A timeout is not a cold start — the request was accepted
                    # and took too long. Retrying costs another full timeout.
                    raise ReaderTimeout(
                        "The model did not answer within {}s.".format(self.timeout)
                    ) from exc
                except httpx.TransportError as exc:
                    # Connection reset / refused: the container is booting.
                    last_error = exc
                    continue

                if response.status_code in WAKE_STATUSES:
                    last_error = httpx.HTTPStatusError(
                        "HTTP {}".format(response.status_code),
                        request=response.request,
                        response=response,
                    )
                    continue

                if response.status_code >= 400:
                    raise ReaderRejected(_error_message(response))

                return response.json()

        raise ReaderAsleep(
            "The model endpoint did not wake within {} attempts. It scales to "
            "zero when idle; wait a moment and try again.".format(attempts)
        ) from last_error


def _error_message(response):
    """Surface vLLM's own complaint rather than a bare status code."""
    try:
        body = response.json()
    except ValueError:
        return "The model rejected the request (HTTP {}).".format(
            response.status_code
        )
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    if isinstance(error, str):
        return error
    return "The model rejected the request (HTTP {}).".format(response.status_code)
