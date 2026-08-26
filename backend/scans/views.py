import logging
import mimetypes
import os
import time
from pathlib import Path

from django.db import transaction
from django.http import FileResponse, Http404
from PIL import UnidentifiedImageError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from .models import Scan, ScanField, ScanReading
from .ocr.engine import run_ocr
from .ocr.merge import merge_field_candidates, overall_confidence
from .ocr.parsers import parse_fields
from .ocr.pdf import DEFAULT_DPI, PdfRenderError, render_pdf_pages
from .ocr.preprocess import load_and_normalize, preprocess_for_ocr
from .serializers import ScanCreateSerializer, ScanDetailSerializer, ScanListSerializer

logger = logging.getLogger(__name__)

LOW_CONFIDENCE_THRESHOLD = 0.6
PDF_RENDER_DPI = DEFAULT_DPI


def _is_pdf(uploaded):
    return os.path.splitext(uploaded.name)[1].lower() == ".pdf"


def _render_pages(uploaded):
    """Return the list of PIL images to OCR — one per PDF page, else one image."""
    uploaded.seek(0)
    if _is_pdf(uploaded):
        return render_pdf_pages(uploaded.read(), dpi=PDF_RENDER_DPI)
    return [load_and_normalize(uploaded)]


def _ocr_page(page, document_type):
    """OCR and parse a single page. Returns (fields, raw_text)."""
    lines = run_ocr(preprocess_for_ocr(page))
    fields = parse_fields(document_type, lines)
    raw_text = "\n".join(line["text"] for line in lines)
    return fields, raw_text


def _read_document(sides, document_type):
    """Read every page of every supplied side and merge them into one result.

    `sides` is an ordered list of (side_name, uploaded_file); the front comes
    first so it wins ties. Each side may itself be a multi-page PDF, and every
    page becomes an independent candidate — a two-page PDF of an ID is usually
    just the front and back in one file.

    Returns (merged_fields, readings), where `readings` is an ordered list of
    (side, page_number, text) — one entry per image actually read.
    """
    candidates = []
    readings = []

    for side, uploaded in sides:
        for page_number, page in enumerate(_render_pages(uploaded), start=1):
            fields, raw_text = _ocr_page(page, document_type)
            candidates.append((side, fields))
            readings.append((side, page_number, raw_text))

    return merge_field_candidates(candidates), readings


def _persist(scan, fields, readings):
    """Replace this scan's stored rows with a fresh set, atomically."""
    with transaction.atomic():
        scan.readings.all().delete()
        scan.fields.all().delete()

        ScanReading.objects.bulk_create([
            ScanReading(scan=scan, side=side, page_number=page, text=text)
            for side, page, text in readings
        ])
        ScanField.objects.bulk_create([
            ScanField(
                scan=scan,
                key=key,
                value=field.get("value"),
                confidence=field.get("confidence") or 0.0,
                matched_by=field.get("matched_by") or None,
                side=field.get("side") or None,
            )
            for key, field in fields.items()
        ])
        scan.save()


class ScanViewSet(viewsets.ModelViewSet):
    """list / retrieve / create only — scans are immutable once created."""

    http_method_names = ["get", "post", "head", "options"]
    queryset = Scan.objects.all()

    def get_queryset(self):
        queryset = Scan.objects.all()
        if not self.request.user.is_staff:
            queryset = queryset.filter(owner=self.request.user)
        if self.action == "list":
            return queryset
        return queryset.prefetch_related("fields", "readings")

    parser_classes = [MultiPartParser]

    def get_serializer_class(self):
        if self.action == "create":
            return ScanCreateSerializer
        if self.action == "list":
            return ScanListSerializer
        return ScanDetailSerializer

    def create(self, request, *args, **kwargs):
        serializer = ScanCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        document_type = serializer.validated_data["document_type"]
        uploaded = serializer.validated_data["file"]
        back_uploaded = serializer.validated_data.get("back_file")

        scan = Scan.objects.create(
            owner=request.user,
            file=uploaded,
            back_file=back_uploaded or None,
            document_type=document_type,
        )

        started_at = time.monotonic()
        error_code = None
        error_status = None
        # Stay bound even if OCR raises before producing anything, so the
        # failed scan is still persisted with an empty result set.
        fields, readings = {}, []
        try:
            # Each page of each side is parsed on its own and the results are
            # merged field by field. Concatenating the images first would break
            # the y-coordinate lookups the keyword extractor relies on.
            sides = [("front", uploaded)]
            if back_uploaded:
                sides.append(("back", back_uploaded))

            fields, readings = _read_document(sides, document_type)
            confidence = overall_confidence(fields)
            found_any = any(field["value"] for field in fields.values())

            scan.overall_confidence = confidence
            scan.status = (
                Scan.Status.SUCCESS
                if confidence >= LOW_CONFIDENCE_THRESHOLD and found_any
                else Scan.Status.LOW_CONFIDENCE
            )
        except PdfRenderError as exc:
            # Encrypted, corrupt, or empty PDF — the caller's problem, not ours.
            scan.status = Scan.Status.FAILED
            scan.error_message = str(exc)
            error_code = "invalid_document"
            error_status = status.HTTP_400_BAD_REQUEST
        except UnidentifiedImageError:
            scan.status = Scan.Status.FAILED
            scan.error_message = "Uploaded file is not a readable image."
            error_code = "invalid_document"
            error_status = status.HTTP_400_BAD_REQUEST
        except Exception:
            logger.exception("OCR processing failed for scan %s", scan.pk)
            scan.status = Scan.Status.FAILED
            scan.error_message = "OCR processing failed unexpectedly."
            error_code = "ocr_failed"
            error_status = status.HTTP_500_INTERNAL_SERVER_ERROR
        finally:
            scan.processing_time_ms = int((time.monotonic() - started_at) * 1000)
            _persist(scan, fields, readings)

        if error_code is not None:
            return Response(
                {
                    "error": error_code,
                    "message": scan.error_message,
                    "scan_id": scan.pk,
                },
                status=error_status,
            )

        output = ScanDetailSerializer(scan, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    def _download(self, file_field):
        if not file_field:
            raise Http404
        filename = Path(file_field.name).name
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return FileResponse(
            file_field.open("rb"),
            as_attachment=True,
            filename=filename,
            content_type=content_type,
        )

    @action(detail=True, methods=["get"], url_path="front-file", url_name="front-file")
    def front_file(self, request, *args, **kwargs):
        return self._download(self.get_object().file)

    @action(detail=True, methods=["get"], url_path="back-file", url_name="back-file")
    def back_file(self, request, *args, **kwargs):
        return self._download(self.get_object().back_file)
