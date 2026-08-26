import logging
import time

from PIL import UnidentifiedImageError
from rest_framework import status, viewsets
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from django.db import transaction

from .models import ExtractionRun, Scan
from .ocr.engines import TESSERACT
from .ocr.merge import overall_confidence
from .ocr.pdf import PdfRenderError
from .ocr.pipeline import read_document
from .ocr.persistence import persist_run
from .serializers import ScanCreateSerializer, ScanDetailSerializer, ScanListSerializer

logger = logging.getLogger(__name__)

# Against the composite score in ocr/merge.py this needs roughly four of
# six fields read cleanly from their labels. See overall_confidence().
LOW_CONFIDENCE_THRESHOLD = 0.6


class ScanViewSet(viewsets.ModelViewSet):
    """list / retrieve / create only — scans are immutable once created."""

    http_method_names = ["get", "post", "head", "options"]
    queryset = Scan.objects.all()

    def get_queryset(self):
        # The detail shape reads both related sets; the list shape reads neither.
        if self.action == "list":
            # The list shape derives overall_confidence from the primary run.
            return Scan.objects.prefetch_related("runs")
        # primary_run() walks runs, and the serializer reads that run's
        # fields and readings.
        return Scan.objects.prefetch_related(
            "runs", "runs__fields", "runs__readings"
        )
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
        engine = TESSERACT

        scan = Scan.objects.create(
            file=uploaded, back_file=back_uploaded or None, document_type=document_type
        )
        run = ExtractionRun.objects.create(scan=scan, engine=engine)

        started_at = time.monotonic()
        error_code = None
        error_status = None
        # Stay bound even if OCR raises before producing anything, so the
        # failed run is still persisted with an empty result set.
        fields, readings = {}, []
        try:
            # Each page of each side is parsed on its own and the results are
            # merged field by field. Concatenating the images first would break
            # the y-coordinate lookups the keyword extractor relies on.
            sides = [("front", uploaded)]
            if back_uploaded:
                sides.append(("back", back_uploaded))

            fields, readings = read_document(sides, document_type, engine=engine)
            confidence = overall_confidence(fields)
            found_any = any(field["value"] for field in fields.values())

            run.overall_confidence = confidence
            run.status = (
                Scan.Status.SUCCESS
                if confidence >= LOW_CONFIDENCE_THRESHOLD and found_any
                else Scan.Status.LOW_CONFIDENCE
            )
        except PdfRenderError as exc:
            # Encrypted, corrupt, or empty PDF — the caller's problem, not ours.
            run.status = Scan.Status.FAILED
            run.error_message = str(exc)
            error_code = "invalid_document"
            error_status = status.HTTP_400_BAD_REQUEST
        except UnidentifiedImageError:
            run.status = Scan.Status.FAILED
            run.error_message = "Uploaded file is not a readable image."
            error_code = "invalid_document"
            error_status = status.HTTP_400_BAD_REQUEST
        except Exception:
            logger.exception("OCR processing failed for scan %s", scan.pk)
            run.status = Scan.Status.FAILED
            run.error_message = "OCR processing failed unexpectedly."
            error_code = "ocr_failed"
            error_status = status.HTTP_500_INTERNAL_SERVER_ERROR
        finally:
            run.processing_time_ms = int((time.monotonic() - started_at) * 1000)
            persist_run(run, fields, readings)
            # Scan-level status mirrors the primary engine's outcome, since a
            # document can also fail before any engine runs.
            scan.status = run.status
            scan.error_message = run.error_message
            scan.save(update_fields=["status", "error_message"])

        if error_code is not None:
            return Response(
                {
                    "error": error_code,
                    "message": run.error_message,
                    "scan_id": scan.pk,
                },
                status=error_status,
            )

        output = ScanDetailSerializer(scan, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)
