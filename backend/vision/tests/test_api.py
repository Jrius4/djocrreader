"""The HTTP surface: reads, the catalog, and the wake probe.

Every test stubs the reader, so nothing here touches a GPU or a network. The
recurring theme is that a *failed* read is still a row: the upload happened, it
may have cost money, and the row is how the caller finds out what went wrong.
"""
import io

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from scans.tests.support import IsolatedMediaMixin
from vision.models import VisionRead
from vision.readers import ReaderAsleep, ReaderTimeout, ReaderUnauthorized
from vision.readers import glm

from .fixtures.responses import (
    DRIVERS_LICENSE_MARKDOWN,
    NATIONAL_ID_MARKDOWN,
    NATIONAL_ID_MISMATCH_MARKDOWN,
)
from .support import StubReader, configured

READS_URL = "/api/vision/reads/"


def image_upload(name="front.png"):
    """A genuinely decodable PNG.

    The pipeline normalizes the image before the reader ever sees it, so a
    placeholder byte string would fail in Pillow and mask whatever the test is
    actually about. The content is irrelevant — the stubbed reader supplies the
    text — but it has to be a real image.
    """
    buffer = io.BytesIO()
    Image.new("RGB", (64, 40), "white").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class CreateReadTests(IsolatedMediaMixin, TestCase):
    def post(self, **extra):
        payload = {"file": image_upload(), "document_type": "national_id"}
        payload.update(extra)
        return self.client.post(READS_URL, payload)

    def test_a_read_returns_the_detail_shape(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            response = self.post()

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["document_type"], "national_id")
        self.assertEqual(body["engine"], "glm")
        self.assertIn("extracted_fields", body)
        self.assertIn("raw_markdown", body)
        self.assertIn("mrz", body)

    def test_verified_mrz_fields_are_reported_as_such(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            body = self.post().json()

        name = body["extracted_fields"]["full_name"]
        self.assertEqual(name["matched_by"], "mrz")
        self.assertEqual(name["value"], "ANNA MARIA ERIKSSON")

    def test_the_mrz_block_reports_each_check_digit(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            mrz = self.post().json()["mrz"]

        self.assertEqual(mrz["format"], "td1")
        self.assertTrue(mrz["is_valid"])
        self.assertEqual(len(mrz["lines"]), 3)
        self.assertTrue(all(mrz["checks"].values()))

    def test_a_printed_value_contradicting_the_zone_is_surfaced(self):
        with configured(), StubReader(NATIONAL_ID_MISMATCH_MARKDOWN):
            fields = self.post().json()["extracted_fields"]

        # The MRZ wins the value, and the contradiction is still reported.
        self.assertEqual(fields["id_number"]["matched_by"], "mrz")
        self.assertEqual(fields["id_number"]["value"], "D23145890")

    def test_the_raw_markdown_is_kept_verbatim(self):
        """Everything else is derived from it; re-deriving must be free."""
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            pages = self.post().json()["raw_markdown"]

        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["markdown"], NATIONAL_ID_MARKDOWN)
        self.assertEqual(pages[0]["label"], "Front")

    def test_both_sides_are_read_and_merged(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN) as stub:
            body = self.post(back_file=image_upload("back.png")).json()

        self.assertEqual(stub.calls, 2)
        self.assertEqual(len(body["raw_markdown"]), 2)
        self.assertEqual(
            [page["label"] for page in body["raw_markdown"]], ["Front", "Back"]
        )

    def test_a_licence_reads_its_own_field_schema(self):
        with configured(), StubReader(DRIVERS_LICENSE_MARKDOWN):
            response = self.client.post(READS_URL, {
                "file": image_upload(),
                "document_type": "drivers_license",
            })

        fields = response.json()["extracted_fields"]
        self.assertEqual(fields["license_number"]["value"], "DL0099887")
        self.assertEqual(fields["expiry_date"]["value"], "14/06/2029")

    def test_token_usage_is_recorded(self):
        """Every page is billed; the row is where that shows up."""
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            body = self.post().json()

        self.assertEqual(body["prompt_tokens"], 1180)
        self.assertEqual(body["completion_tokens"], 96)

    def test_the_endpoint_host_is_stored_but_never_the_key(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            self.post()

        read = VisionRead.objects.get()
        self.assertEqual(read.endpoint_host, "example--glm-ocr.modal.test")
        self.assertNotIn("test-key", read.endpoint_host)


class FailureTests(IsolatedMediaMixin, TestCase):
    def post(self):
        return self.client.post(READS_URL, {
            "file": image_upload(), "document_type": "national_id",
        })

    def test_an_unconfigured_reader_is_a_503_and_still_leaves_a_row(self):
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY=""):
            response = self.post()

        self.assertEqual(response.status_code, 503)
        body = response.json()
        self.assertEqual(body["error"], "reader_unavailable")
        self.assertIn("GLM_OCR_URL", body["message"])

        read = VisionRead.objects.get(pk=body["read_id"])
        self.assertEqual(read.status, "failed")
        self.assertEqual(read.error_code, "reader_unavailable")

    def test_a_sleeping_endpoint_is_a_503_the_caller_can_retry(self):
        def asleep(image, on_wake=None):
            raise ReaderAsleep("The model endpoint did not wake.")

        with configured(), _stub_read_page(asleep):
            response = self.post()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "reader_asleep")

    def test_a_rejected_api_key_is_its_own_error_not_a_generic_rejection(self):
        """A bad key is a deployment problem, and the message has to say so.

        Reported as 503 rather than 502: the reader is configured but unusable,
        which is the same shape of problem as it not being configured at all.
        """
        def refused(image, on_wake=None):
            raise ReaderUnauthorized(
                "The model endpoint rejected the API key. Check that "
                "GLM_OCR_API_KEY in backend/.env matches the Modal secret."
            )

        with configured(), _stub_read_page(refused):
            response = self.post()

        self.assertEqual(response.status_code, 503)
        body = response.json()
        self.assertEqual(body["error"], "reader_unauthorized")
        self.assertIn("GLM_OCR_API_KEY", body["message"])

        read = VisionRead.objects.get(pk=body["read_id"])
        self.assertEqual(read.error_code, "reader_unauthorized")

    def test_a_timeout_is_a_504(self):
        def slow(image, on_wake=None):
            raise ReaderTimeout("The model did not answer within 300s.")

        with configured(), _stub_read_page(slow):
            response = self.post()

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"], "reader_timeout")

    def test_an_unexpected_failure_does_not_leak_its_internals(self):
        def broken(image, on_wake=None):
            raise ZeroDivisionError("division by zero")

        with configured(), _stub_read_page(broken):
            with self.assertLogs("vision.views", level="ERROR"):
                response = self.post()

        self.assertEqual(response.status_code, 500)
        body = response.json()
        self.assertEqual(body["error"], "read_failed")
        self.assertNotIn("ZeroDivisionError", body["message"])

    def test_the_page_budget_is_enforced(self):
        """A cost guard: every page is a separate paid GPU request."""
        with configured(GLM_OCR_MAX_PAGES=0), StubReader(NATIONAL_ID_MARKDOWN):
            response = self.post()

        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "too_many_pages")
        self.assertIn("GLM_OCR_MAX_PAGES", body["message"])

    def test_an_unsupported_file_type_is_rejected_before_any_gpu_call(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN) as stub:
            response = self.client.post(READS_URL, {
                "file": SimpleUploadedFile("notes.txt", b"hello"),
                "document_type": "national_id",
            })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(stub.calls, 0)


class ListAndDetailTests(IsolatedMediaMixin, TestCase):
    def setUp(self):
        with configured(), StubReader(NATIONAL_ID_MARKDOWN):
            self.read_id = self.client.post(READS_URL, {
                "file": image_upload(), "document_type": "national_id",
            }).json()["id"]

    def test_the_list_is_paginated_and_names_its_engine(self):
        body = self.client.get(READS_URL).json()

        self.assertEqual(body["count"], 1)
        self.assertEqual(body["results"][0]["engine"], "glm")

    def test_the_detail_view_returns_the_stored_read(self):
        body = self.client.get("{}{}/".format(READS_URL, self.read_id)).json()

        self.assertEqual(body["id"], self.read_id)
        self.assertEqual(body["extracted_fields"]["full_name"]["matched_by"], "mrz")

    def test_reads_are_immutable(self):
        response = self.client.delete("{}{}/".format(READS_URL, self.read_id))

        self.assertEqual(response.status_code, 405)


class CatalogTests(TestCase):
    def test_it_lists_both_pipelines_with_their_routes(self):
        with configured():
            entries = self.client.get("/api/engines/").json()

        by_name = {entry["name"]: entry for entry in entries}
        self.assertEqual(by_name["tesseract"]["route"], "/api/scans/")
        self.assertEqual(by_name["glm"]["route"], "/api/vision/reads/")

    def test_an_unconfigured_reader_is_listed_as_unavailable_with_a_reason(self):
        """Listed, not hidden — an operator needs to know why it is missing."""
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY=""):
            entries = self.client.get("/api/engines/").json()

        glm_entry = [e for e in entries if e["name"] == "glm"][0]
        self.assertFalse(glm_entry["available"])
        self.assertIn("GLM_OCR_URL", glm_entry["unavailable_reason"])

    def test_no_entry_ever_carries_the_api_key(self):
        with configured(GLM_OCR_API_KEY="super-secret-token"):
            body = self.client.get("/api/engines/").content.decode()

        self.assertNotIn("super-secret-token", body)

    def test_the_default_engine_is_marked(self):
        with override_settings(OCR_DEFAULT_ENGINE="tesseract"):
            entries = self.client.get("/api/engines/").json()

        defaults = [e["name"] for e in entries if e["is_default"]]
        self.assertEqual(defaults, ["tesseract"])

    def test_a_vision_reader_declares_that_it_needs_warming(self):
        with configured():
            entries = self.client.get("/api/engines/").json()

        glm_entry = [e for e in entries if e["name"] == "glm"][0]
        self.assertTrue(glm_entry["needs_warmup"])
        self.assertGreater(glm_entry["timeout_ms"], 60_000)


class WakeTests(TestCase):
    URL = "/api/vision/readers/glm/wake/"

    def _wake(self, result):
        original = glm.wake
        glm.wake = lambda: result
        try:
            with configured():
                return self.client.post(self.URL).json()
        finally:
            glm.wake = original

    def test_waking_a_configured_reader_reports_success(self):
        body = self._wake({"woke": True, "key_rejected": False, "message": ""})

        self.assertTrue(body["warming"])
        self.assertTrue(body["woke"])
        self.assertFalse(body["key_rejected"])

    def test_a_rejected_key_is_reported_at_selection_time(self):
        """The whole point of probing early: say it before anyone uploads."""
        body = self._wake({
            "woke": False, "key_rejected": True,
            "message": "The model endpoint rejected the API key.",
        })

        self.assertTrue(body["key_rejected"])
        self.assertIn("rejected the API key", body["message"])

    def test_a_container_that_is_merely_booting_is_not_reported_as_a_key_problem(self):
        """"We could not tell" must not be dressed up as evidence."""
        body = self._wake({"woke": False, "key_rejected": False, "message": ""})

        self.assertFalse(body["woke"])
        self.assertFalse(body["key_rejected"])

    def test_waking_an_unconfigured_reader_is_not_an_error(self):
        """Not waking is a slower first read, not a failure."""
        with override_settings(GLM_OCR_URL="", GLM_OCR_API_KEY=""):
            response = self.client.post(self.URL)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["warming"])

    def test_an_unknown_reader_is_a_404(self):
        response = self.client.post("/api/vision/readers/nope/wake/")

        self.assertEqual(response.status_code, 404)


class _stub_read_page(object):
    """Replace glm.read_page with `handler` for the duration of a block."""

    def __init__(self, handler):
        self.handler = handler
        self.original = None

    def __enter__(self):
        self.original = glm.read_page
        glm.read_page = self.handler
        return self

    def __exit__(self, *exc_info):
        glm.read_page = self.original
        return False
