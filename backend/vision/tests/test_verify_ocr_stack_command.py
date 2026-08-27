"""Offline tests for the opt-in OCR stack verification command."""

import io
from unittest import mock

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from scans.models import Scan
from scans.ocr.pdf import render_pdf_pages
from scans.tests.support import IsolatedMediaMixin
from vision.management.commands import verify_ocr_stack as command_module
from vision.models import VisionField, VisionPage, VisionRead


class FixtureTests(TestCase):
    def test_fixtures_are_decodable_and_have_the_expected_page_counts(self):
        fixtures = command_module.build_fixtures("fixed-token")

        self.assertEqual(fixtures.token, "fixed-token")
        self.assertEqual(len(render_pdf_pages(fixtures.pdf)), 1)
        self.assertEqual(len(render_pdf_pages(fixtures.two_page_pdf)), 2)
        self.assertTrue(fixtures.png.startswith(b"\x89PNG"))
        self.assertTrue(fixtures.pdf.startswith(b"%PDF"))


class LocalCommandTests(TestCase):
    def test_paid_calls_are_skipped_without_the_explicit_flag(self):
        output = io.StringIO()
        with (
            mock.patch.object(command_module.Command, "_run_local_checks", return_value=42.0),
            mock.patch.object(command_module.Command, "_run_live_checks") as live,
        ):
            call_command("verify_ocr_stack", stdout=output)

        live.assert_not_called()
        self.assertIn("Live GLM checks skipped", output.getvalue())

    def test_local_check_exercises_binary_preprocessing_and_classical_ocr(self):
        fixtures = command_module.build_fixtures("local")
        recognized = [
            {"text": "OCR STACK VERIFICATION"},
            {"text": "FULL NAME SAFETY TESTER"},
        ]
        command = command_module.Command(stdout=io.StringIO(), stderr=io.StringIO())
        with (
            mock.patch.object(command_module.tesseract, "run", return_value=recognized) as run,
            mock.patch.object(command_module.time, "monotonic", side_effect=[1.0, 1.1]),
        ):
            elapsed = command._run_local_checks(fixtures)

        self.assertAlmostEqual(elapsed, 100.0)
        run.assert_called_once()

    def test_invalid_run_count_is_rejected_before_any_live_call(self):
        with self.assertRaisesMessage(CommandError, "--runs must be at least 1"):
            call_command("verify_ocr_stack", runs=0)


class LiveCommandTests(IsolatedMediaMixin, TestCase):
    def setUp(self):
        self.unrelated = VisionRead.objects.create(
            file=ContentFile(b"unrelated", name="unrelated.png"),
            document_type=Scan.DocumentType.NATIONAL_ID,
        )

    def test_mocked_live_run_validates_and_removes_only_its_own_results(self):
        fake = FakeApiClient()
        output = io.StringIO()
        clock = _clock_for_submissions(5)  # two PNG/PDF pairs plus two-page PDF

        with (
            mock.patch.object(command_module.Command, "_run_local_checks", return_value=25.0),
            mock.patch.object(command_module.httpx, "Client", return_value=fake),
            mock.patch.object(command_module.time, "monotonic", side_effect=clock),
        ):
            call_command(
                "verify_ocr_stack",
                live_glm=True,
                runs=2,
                stdout=output,
            )

        self.assertTrue(VisionRead.objects.filter(pk=self.unrelated.pk).exists())
        self.assertEqual(VisionRead.objects.count(), 1)
        self.assertEqual(fake.wake_calls, 1)
        self.assertEqual(fake.read_calls, 5)
        self.assertTrue(fake.created_ids)
        self.assertTrue(all(not fake.storage.exists(name) for name in fake.file_names))
        self.assertIn("two-page ordering/merge passed", output.getvalue())
        self.assertIn("Deleted 5 synthetic VisionRead row(s)", output.getvalue())

    def test_keep_results_preserves_the_synthetic_rows_and_media(self):
        fake = FakeApiClient()
        output = io.StringIO()
        clock = _clock_for_submissions(3)  # one PNG/PDF pair plus two-page PDF

        with (
            mock.patch.object(command_module.Command, "_run_local_checks", return_value=25.0),
            mock.patch.object(command_module.httpx, "Client", return_value=fake),
            mock.patch.object(command_module.time, "monotonic", side_effect=clock),
        ):
            call_command(
                "verify_ocr_stack",
                live_glm=True,
                runs=1,
                keep_results=True,
                stdout=output,
            )

        self.assertEqual(VisionRead.objects.count(), 4)
        self.assertTrue(all(fake.storage.exists(name) for name in fake.file_names))
        self.assertIn("Kept synthetic VisionRead rows", output.getvalue())

    def test_rejected_wake_key_fails_without_echoing_the_endpoint_message(self):
        fake = FakeApiClient(key_rejected=True, rejection_message="secret-value")
        with (
            mock.patch.object(command_module.Command, "_run_local_checks", return_value=25.0),
            mock.patch.object(command_module.httpx, "Client", return_value=fake),
            mock.patch.object(command_module.time, "monotonic", return_value=0.0),
        ):
            with self.assertRaises(CommandError) as raised:
                call_command("verify_ocr_stack", live_glm=True)

        self.assertIn("rejected the API key", str(raised.exception))
        self.assertNotIn("secret-value", str(raised.exception))

    def test_markers_are_read_from_the_verbatim_answer_not_the_derived_text(self):
        """A title line survives in raw_markdown but not in raw_ocr_text.

        `raw_ocr_text` is built from field extraction's label/value line records,
        so a standalone heading is dropped from it. Checking markers against that
        field failed every live run against a model that had read the page
        perfectly. This pins the check to the field that quotes the model.
        """
        fake = FakeApiClient()
        with (
            mock.patch.object(command_module.Command, "_run_local_checks", return_value=25.0),
            mock.patch.object(command_module.httpx, "Client", return_value=fake),
            mock.patch.object(
                command_module.time, "monotonic",
                side_effect=_clock_for_submissions(64),
            ),
        ):
            call_command("verify_ocr_stack", live_glm=True, runs=1)

        # The first submission is the single-page PNG. Its derived text really
        # is missing the marker the command asserts on, so a green run above
        # proves the command read raw_markdown rather than raw_ocr_text.
        body = fake.bodies[0]
        self.assertIn("OCR STACK VERIFICATION", body["raw_markdown"][0]["markdown"])
        self.assertNotIn("OCR STACK VERIFICATION", body["raw_ocr_text"])


class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class FakeApiClient:
    """In-process stand-in for Django's HTTP API; it never opens a socket."""

    def __init__(self, key_rejected=False, rejection_message=""):
        self.key_rejected = key_rejected
        self.rejection_message = rejection_message
        self.wake_calls = 0
        self.read_calls = 0
        self.created_ids = []
        self.file_names = []
        self.storage = None
        self.bodies = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def post(self, url, data=None, files=None):
        if url.endswith("/readers/glm/wake/"):
            self.wake_calls += 1
            return FakeResponse(200, {
                "available": True,
                "woke": not self.key_rejected,
                "key_rejected": self.key_rejected,
                "message": self.rejection_message,
            })

        self.read_calls += 1
        filename, payload, _content_type = files["file"]
        two_page = "two-page" in filename
        markers = (
            ["OCR VERIFICATION PAGE ONE", "OCR VERIFICATION PAGE TWO"]
            if two_page else ["OCR STACK VERIFICATION"]
        )
        read = VisionRead.objects.create(
            file=ContentFile(payload, name=filename),
            document_type=data["document_type"],
            reader="glm",
            status=Scan.Status.SUCCESS,
            processing_time_ms=110,
            prompt_tokens=1200,
            completion_tokens=90,
        )
        self.storage = read.file.storage
        self.file_names.append(read.file.name)
        self.created_ids.append(read.pk)

        page_bodies = []
        for index, marker in enumerate(markers, start=1):
            if two_page and index == 1:
                page_text = marker + "\nFULL NAME: SAFETY TESTER\nDATE OF BIRTH: 12/05/1990"
            elif two_page:
                page_text = marker + "\nID NO: CM12345678AB9C"
            else:
                page_text = (
                    marker + "\nFULL NAME: SAFETY TESTER\n"
                    "ID NO: CM12345678AB9C\nDATE OF BIRTH: 12/05/1990"
                )
            VisionPage.objects.create(
                read=read,
                side="front",
                page_number=index,
                raw_markdown=page_text,
                # Not `page_text`. The real pipeline derives `text` from the
                # label/value line records, which drops standalone title
                # lines. A fake that conflates the two cannot catch a check
                # that reads the derived field where it meant the verbatim one.
                text=_derived_text(page_text),
                latency_ms=80,
            )
            page_bodies.append({
                "label": "Front p{}".format(index) if two_page else "Front",
                "side": "front",
                "page_number": index,
                "markdown": page_text,
            })

        fields = {}
        for key, value in command_module.EXPECTED_FIELDS.items():
            VisionField.objects.create(
                read=read,
                key=key,
                value=value,
                confidence=0.9,
                matched_by="label",
                side="front",
            )
            fields[key] = {
                "value": value,
                "confidence": 0.9,
                "matched_by": "label",
                "side": "front",
                "disagrees_with_mrz": False,
            }

        body = {
            "id": read.pk,
            "raw_ocr_text": "\n".join(
                _derived_text(page["markdown"]) for page in page_bodies
            ),
            "raw_markdown": page_bodies,
            "extracted_fields": fields,
            "prompt_tokens": read.prompt_tokens,
            "completion_tokens": read.completion_tokens,
            "processing_time_ms": read.processing_time_ms,
        }
        self.bodies.append(body)
        return FakeResponse(201, body)


def _derived_text(markdown):
    """Approximate what field extraction leaves in `VisionPage.text`.

    The real derivation keeps only lines it paired into label/value records, so
    a bare title line is dropped. Only that one property matters here: it is
    what distinguishes the derived field from the verbatim markdown.
    """
    return "\n".join(line for line in markdown.splitlines() if ":" in line)


def _clock_for_submissions(count):
    """One wake deadline read, then a stable 100ms for each submission."""
    values = [0.0]
    for index in range(count):
        values.extend([index + 1.0, index + 1.1])
    return values
