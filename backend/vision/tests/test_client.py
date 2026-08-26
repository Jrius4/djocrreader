"""The HTTP transport, and the config guardrails around it.

No test here opens a socket: httpx's MockTransport stands in for the network,
and the retry sleeps are patched out. The behaviour being pinned is the one
that is easy to get wrong and expensive to discover in production — a sleeping
Modal container resets the connection rather than returning a status, so a
client that retries only bad statuses reports "endpoint unreachable" on every
first call after an idle period.
"""
import logging

import httpx
from django.test import SimpleTestCase, override_settings

from vision.readers import (
    ReaderAsleep,
    ReaderRejected,
    ReaderTimeout,
    ReaderUnauthorized,
    ReaderUnavailable,
)
from vision.readers import glm
from vision.readers.client import VisionEndpoint, endpoint_host

from .fixtures.responses import chat_response
from .support import configured


class TransportTests(SimpleTestCase):
    def setUp(self):
        import vision.readers.client as client_module
        self.client_module = client_module
        self._original_sleep = client_module.time.sleep
        client_module.time.sleep = lambda seconds: None
        self._original_client = client_module.httpx.Client

    def tearDown(self):
        self.client_module.time.sleep = self._original_sleep
        self.client_module.httpx.Client = self._original_client

    def _endpoint(self, handler, retry_delays=(0, 8, 15, 25)):
        transport = httpx.MockTransport(handler)
        real_client = self._original_client

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client(*args, **kwargs)

        self.client_module.httpx.Client = factory
        return VisionEndpoint(
            url="https://example--glm-ocr.modal.test",
            api_key="test-key-not-a-real-secret",
            model="glm-ocr",
            timeout=30,
            retry_delays=list(retry_delays),
        )

    def test_a_warm_endpoint_answers_on_the_first_try(self):
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json=chat_response("HELLO"))

        body = self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(len(calls), 1)
        self.assertEqual(body["choices"][0]["message"]["content"], "HELLO")

    def test_the_bearer_token_is_sent(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json=chat_response("HELLO"))

        self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(seen["auth"], "Bearer test-key-not-a-real-secret")

    def test_a_503_is_retried_because_the_container_is_waking(self):
        statuses = [503, 503, 200]

        def handler(request):
            status = statuses.pop(0)
            if status != 200:
                return httpx.Response(status, text="waking")
            return httpx.Response(200, json=chat_response("AWAKE"))

        body = self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(body["choices"][0]["message"]["content"], "AWAKE")
        self.assertEqual(statuses, [])

    def test_a_connection_reset_is_retried_too(self):
        """The failure mode a status-only retry policy misses entirely."""
        attempts = {"count": 0}

        def handler(request):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ConnectError("connection reset by peer")
            return httpx.Response(200, json=chat_response("AWAKE"))

        body = self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(body["choices"][0]["message"]["content"], "AWAKE")
        self.assertEqual(attempts["count"], 2)

    def test_exhausting_the_ladder_reports_the_endpoint_as_asleep(self):
        def handler(request):
            raise httpx.ConnectError("connection reset by peer")

        with self.assertRaises(ReaderAsleep) as caught:
            self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertIn("scales to zero", str(caught.exception))

    def test_a_4xx_is_not_retried_and_surfaces_the_models_own_message(self):
        """Retrying a 400 just burns the timeout budget for no reason."""
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(400, json={
                "error": {"message": "max_tokens must be less than max_model_len"}
            })

        with self.assertRaises(ReaderRejected) as caught:
            self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(len(calls), 1)
        self.assertIn("max_model_len", str(caught.exception))

    def test_a_401_is_never_retried(self):
        """The failure this whole change is about.

        A wrong key is refused identically every time, so the wake ladder can
        only spend 48 seconds proving it. Worse, before the proxy was fixed the
        rejection arrived as a dropped connection, which the ladder treats as a
        cold start — so a bad key reported itself as "the endpoint did not
        wake", sending whoever was debugging to Modal instead of to their .env.
        """
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

        with self.assertRaises(ReaderUnauthorized) as caught:
            self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(len(calls), 1)
        self.assertNotIsInstance(caught.exception, ReaderAsleep)

    def test_the_401_message_says_what_to_go_and_check(self):
        def handler(request):
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

        with self.assertRaises(ReaderUnauthorized) as caught:
            self._endpoint(handler).chat({"model": "glm-ocr"})

        message = str(caught.exception)
        self.assertIn("GLM_OCR_API_KEY", message)
        self.assertIn("Modal secret", message)
        self.assertIn("cannot be read back", message)
        self.assertIn("rotate", message)
        self.assertIn("redeploy", message)
        # And it still relays what the endpoint itself said.
        self.assertIn("Unauthorized", message)

    def test_a_403_is_treated_the_same_way(self):
        def handler(request):
            return httpx.Response(403, json={"error": {"message": "Forbidden"}})

        with self.assertRaises(ReaderUnauthorized):
            self._endpoint(handler).chat({"model": "glm-ocr"})

    def test_the_probe_reports_a_bad_key_rather_than_a_bare_status(self):
        """The probe is the earliest, cheapest place to catch a wrong key."""
        def handler(request):
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

        with self.assertRaises(ReaderUnauthorized):
            self._endpoint(handler).models()

    def test_an_auth_failure_never_echoes_the_key_back(self):
        def handler(request):
            return httpx.Response(401, json={
                "error": {
                    "message": (
                        "Invalid API key test-key-not-a-real-secret; use another"
                    )
                }
            })

        with self.assertRaises(ReaderUnauthorized) as caught:
            self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertNotIn("test-key-not-a-real-secret", str(caught.exception))
        self.assertIn("[REDACTED]", str(caught.exception))

    def test_a_timeout_is_not_a_cold_start_and_is_not_retried(self):
        calls = []

        def handler(request):
            calls.append(request)
            raise httpx.ReadTimeout("too slow")

        with self.assertRaises(ReaderTimeout):
            self._endpoint(handler).chat({"model": "glm-ocr"})

        self.assertEqual(len(calls), 1)

    def test_wake_progress_is_reported_as_attempt_out_of_total(self):
        """The first call is attempt 1, so the first *retry* reports 2 of 4.

        The UI shows this verbatim ("waking it up, attempt 2/4"), so the
        numbers have to mean overall attempts, not retries.
        """
        statuses = [502, 200]
        seen = []

        def handler(request):
            status = statuses.pop(0)
            if status != 200:
                return httpx.Response(status)
            return httpx.Response(200, json=chat_response("AWAKE"))

        self._endpoint(handler).chat(
            {"model": "glm-ocr"},
            on_wake=lambda attempt, total: seen.append((attempt, total)),
        )

        self.assertEqual(seen, [(2, 4)])


class WakeProbeTests(SimpleTestCase):
    """glm.wake() must tell a booting container apart from a bad key."""

    def setUp(self):
        import vision.readers.client as client_module
        self.client_module = client_module
        self._original_client = client_module.httpx.Client

    def tearDown(self):
        self.client_module.httpx.Client = self._original_client

    def _serve(self, handler):
        transport = httpx.MockTransport(handler)
        real_client = self._original_client

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client(*args, **kwargs)

        self.client_module.httpx.Client = factory

    def test_a_reachable_endpoint_reports_that_it_woke(self):
        self._serve(lambda request: httpx.Response(200, json={"data": []}))

        with configured():
            result = glm.wake()

        self.assertTrue(result["woke"])
        self.assertFalse(result["key_rejected"])

    def test_a_rejected_key_is_named_as_such(self):
        self._serve(lambda request: httpx.Response(
            401, json={"error": {"message": "Unauthorized"}}))

        with configured():
            result = glm.wake()

        self.assertFalse(result["woke"])
        self.assertTrue(result["key_rejected"])
        self.assertIn("GLM_OCR_API_KEY", result["message"])

    def test_a_container_still_booting_is_not_blamed_on_the_key(self):
        """A probe that cannot connect proves nothing about the credential."""
        def handler(request):
            raise httpx.ConnectError("connection reset by peer")

        self._serve(handler)
        with configured():
            result = glm.wake()

        self.assertFalse(result["woke"])
        self.assertFalse(result["key_rejected"])
        self.assertEqual(result["message"], "")

    def test_the_probe_never_raises_into_the_request(self):
        """Not waking is a slower first read, never an error worth surfacing."""
        def handler(request):
            raise httpx.ConnectError("boom")

        self._serve(handler)
        with configured():
            glm.wake()  # must not raise


class SecretHandlingTests(SimpleTestCase):
    def test_the_host_helper_never_carries_credentials(self):
        host = endpoint_host("https://example--glm-ocr.modal.test/v1/models")

        self.assertEqual(host, "example--glm-ocr.modal.test")

    def test_retry_logging_names_the_host_not_the_key(self):
        import vision.readers.client as client_module

        original_sleep = client_module.time.sleep
        original_client = client_module.httpx.Client
        client_module.time.sleep = lambda seconds: None

        def handler(request):
            raise httpx.ConnectError("reset")

        transport = httpx.MockTransport(handler)

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return original_client(*args, **kwargs)

        client_module.httpx.Client = factory
        instance = VisionEndpoint(
            url="https://example--glm-ocr.modal.test",
            api_key="super-secret-token",
            model="glm-ocr",
            timeout=5,
            retry_delays=[0, 1],
        )
        try:
            with self.assertLogs("vision.readers.client", level=logging.INFO) as logs:
                with self.assertRaises(ReaderAsleep):
                    instance.chat({"model": "glm-ocr"})
        finally:
            client_module.time.sleep = original_sleep
            client_module.httpx.Client = original_client

        joined = "\n".join(logs.output)
        self.assertIn("example--glm-ocr.modal.test", joined)
        self.assertNotIn("super-secret-token", joined)


class ConfigTests(SimpleTestCase):
    def test_an_unconfigured_url_makes_the_reader_unavailable(self):
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY="k"):
            available, reason = glm.status()

        self.assertFalse(available)
        self.assertIn("GLM_OCR_URL", reason)

    def test_an_unconfigured_key_makes_the_reader_unavailable(self):
        with override_settings(GLM_OCR_URL="https://x.test", GLM_OCR_API_KEY=""):
            available, reason = glm.status()

        self.assertFalse(available)
        self.assertIn("GLM_OCR_API_KEY", reason)

    def test_the_unavailable_reason_never_quotes_the_key(self):
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY="super-secret-token"):
            _available, reason = glm.status()

        self.assertNotIn("super-secret-token", reason)

    def test_a_full_configuration_is_available(self):
        with configured():
            available, reason = glm.status()

        self.assertTrue(available)
        self.assertEqual(reason, "")

    def test_max_tokens_above_the_context_window_is_refused(self):
        """The documented 400: the image prompt needs room inside the window."""
        with configured(GLM_OCR_MAX_TOKENS=32768):
            available, reason = glm.status()

        self.assertFalse(available)
        self.assertIn("context window", reason)

    def test_config_raises_rather_than_silently_returning_junk(self):
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY=""):
            with self.assertRaises(ReaderUnavailable):
                glm.config()

    def test_changing_the_prompt_contract_warns_loudly(self):
        with configured(GLM_OCR_PROMPT="Please read this ID"):
            with self.assertLogs("vision.readers.glm", level=logging.WARNING) as logs:
                glm.config()

        self.assertIn("Text Recognition:", "\n".join(logs.output))


class ConfidenceTests(SimpleTestCase):
    def test_logprobs_become_a_mean_linear_probability(self):
        body = chat_response("X", logprobs=[0.0, 0.0])

        self.assertAlmostEqual(glm.mean_token_probability(body), 1.0)

    def test_a_response_without_logprobs_reports_no_measurement(self):
        """None, not zero — the caller falls back rather than scoring it badly."""
        self.assertIsNone(glm.mean_token_probability(chat_response("X")))

    def test_the_result_stays_inside_the_contract_range(self):
        body = chat_response("X", logprobs=[-4.0, -0.1, -0.02])
        value = glm.mean_token_probability(body)

        self.assertTrue(0.0 <= value <= 1.0)


class EncodingTests(SimpleTestCase):
    def test_a_large_image_is_downscaled_before_encoding(self):
        """Token count scales with pixels, and every page is a paid request."""
        from PIL import Image

        url = glm.encode_image(Image.new("RGB", (6000, 3000)), max_edge_px=1000)

        self.assertTrue(url.startswith("data:image/png;base64,"))
        decoded = _decode(url)
        self.assertEqual(max(decoded.size), 1000)

    def test_a_small_image_is_left_alone(self):
        from PIL import Image

        url = glm.encode_image(Image.new("RGB", (400, 200)), max_edge_px=2000)

        self.assertEqual(_decode(url).size, (400, 200))


def _decode(data_url):
    import base64
    import io

    from PIL import Image

    payload = data_url.split(",", 1)[1]
    return Image.open(io.BytesIO(base64.b64decode(payload)))
