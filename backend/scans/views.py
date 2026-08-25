import logging
import time

from PIL import UnidentifiedImageError
from rest_framework import status, viewsets
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from .models import Scan
from .ocr.engine import run_ocr
from .ocr.parsers import parse_fields
from .ocr.preprocess import load_and_normalize
from .serializers import ScanCreateSerializer, ScanDetailSerializer, ScanListSerializer

logger = logging.getLogger(__name__)

LOW_CONFIDENCE_THRESHOLD = 0.6


class ScanViewSet(viewsets.ModelViewSet):
    """list / retrieve / create only — scans are immutable once created."""

    http_method_names = ["get", "post", "head", "options"]
    queryset = Scan.objects.all()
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
        image_file = serializer.validated_data["image"]

        scan = Scan.objects.create(image=image_file, document_type=document_type)

        started_at = time.monotonic()
        try:
            image_file.seek(0)
            image = load_and_normalize(image_file)
            lines = run_ocr(image)
            fields = parse_fields(document_type, lines)

            found_confidences = [f["confidence"] for f in fields.values() if f["value"]]
            overall_confidence = (
                sum(found_confidences) / len(found_confidences) if found_confidences else 0.0
            )

            scan.extracted_fields = fields
            scan.raw_ocr_text = "\n".join(line["text"] for line in lines)
            scan.overall_confidence = overall_confidence
            scan.status = (
                Scan.Status.SUCCESS
                if overall_confidence >= LOW_CONFIDENCE_THRESHOLD and found_confidences
                else Scan.Status.LOW_CONFIDENCE
            )
        except UnidentifiedImageError:
            scan.status = Scan.Status.FAILED
            scan.error_message = "Uploaded file is not a readable image."
        except Exception:
            logger.exception("OCR processing failed for scan %s", scan.pk)
            scan.status = Scan.Status.FAILED
            scan.error_message = "OCR processing failed unexpectedly."
        finally:
            scan.processing_time_ms = int((time.monotonic() - started_at) * 1000)
            scan.save()

        if scan.status == Scan.Status.FAILED:
            return Response(
                {"error": "ocr_failed", "message": scan.error_message},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        output = ScanDetailSerializer(scan, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)
