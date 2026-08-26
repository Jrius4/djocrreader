import logging
import time

from PIL import UnidentifiedImageError
from rest_framework import status, viewsets
from rest_framework.decorators import api_view
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from django.conf import settings

from scans.models import Scan
from scans.ocr.merge import overall_confidence
from scans.ocr.pdf import PdfRenderError
from scans.views import LOW_CONFIDENCE_THRESHOLD

from .models import VisionRead
from .persistence import persist_read
from .pipeline import TooManyPages, read_document
from .readers import (
    READER_NAMES,
    ReaderAsleep,
    ReaderRejected,
    ReaderTimeout,
    ReaderUnauthorized,
    ReaderUnavailable,
    get_reader,
    reader_status,
)
from .serializers import (
    VisionReadCreateSerializer,
    VisionReadDetailSerializer,
    VisionReadListSerializer,
)

logger = logging.getLogger(__name__)

# Reader failure -> (error code, HTTP status). Mirrors the scans view's shape
# so the frontend's one error normalizer handles both apps.
FAILURES = [
    (ReaderUnavailable, VisionRead.Error.READER_UNAVAILABLE,
     status.HTTP_503_SERVICE_UNAVAILABLE),
    # Configured, reachable, and refusing us: a deployment problem rather than
    # a bad request, so it sits with "unavailable" rather than with the 4xx.
    (ReaderUnauthorized, VisionRead.Error.READER_UNAUTHORIZED,
     status.HTTP_503_SERVICE_UNAVAILABLE),
    (ReaderAsleep, VisionRead.Error.READER_ASLEEP,
     status.HTTP_503_SERVICE_UNAVAILABLE),
    (ReaderTimeout, VisionRead.Error.READER_TIMEOUT,
     status.HTTP_504_GATEWAY_TIMEOUT),
    (ReaderRejected, VisionRead.Error.READER_REJECTED,
     status.HTTP_502_BAD_GATEWAY),
    (TooManyPages, VisionRead.Error.TOO_MANY_PAGES,
     status.HTTP_400_BAD_REQUEST),
    (PdfRenderError, VisionRead.Error.INVALID_DOCUMENT,
     status.HTTP_400_BAD_REQUEST),
    (UnidentifiedImageError, VisionRead.Error.INVALID_DOCUMENT,
     status.HTTP_400_BAD_REQUEST),
]


class VisionReadViewSet(viewsets.ModelViewSet):
    """list / retrieve / create only — a read is immutable once made."""

    http_method_names = ["get", "post", "head", "options"]
    queryset = VisionRead.objects.all()
    parser_classes = [MultiPartParser]

    def get_queryset(self):
        if self.action == "list":
            return VisionRead.objects.all()
        return VisionRead.objects.prefetch_related("pages", "fields").select_related("mrz")

    def get_serializer_class(self):
        if self.action == "create":
            return VisionReadCreateSerializer
        if self.action == "list":
            return VisionReadListSerializer
        return VisionReadDetailSerializer

    def create(self, request, *args, **kwargs):
        serializer = VisionReadCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        document_type = serializer.validated_data["document_type"]
        uploaded = serializer.validated_data["file"]
        back_uploaded = serializer.validated_data.get("back_file")
        reader_name = serializer.validated_data.get(
            "reader"
        ) or default_reader()

        read = VisionRead.objects.create(
            file=uploaded,
            back_file=back_uploaded or None,
            document_type=document_type,
            reader=reader_name,
        )
        _stamp_endpoint(read, reader_name)

        started_at = time.monotonic()
        error_status = None
        result = None
        try:
            sides = [("front", uploaded)]
            if back_uploaded:
                sides.append(("back", back_uploaded))

            result = read_document(sides, document_type, reader_name)
            confidence = overall_confidence(result.fields)
            found_any = any(field.get("value") for field in result.fields.values())

            read.overall_confidence = confidence
            read.prompt_tokens = result.prompt_tokens
            read.completion_tokens = result.completion_tokens
            read.status = (
                Scan.Status.SUCCESS
                if confidence >= LOW_CONFIDENCE_THRESHOLD and found_any
                else Scan.Status.LOW_CONFIDENCE
            )
        except Exception as exc:  # noqa: BLE001 - mapped below, never swallowed
            error_status = self._record_failure(read, exc)
        finally:
            read.processing_time_ms = int((time.monotonic() - started_at) * 1000)
            # A failed read is persisted too: the upload happened, it cost the
            # user something, and the row is how they find out why it failed.
            persist_read(read, result or _empty_result())

        if error_status is not None:
            return Response(
                {
                    "error": read.error_code,
                    "message": read.error_message,
                    "read_id": read.pk,
                },
                status=error_status,
            )

        output = VisionReadDetailSerializer(read, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    def _record_failure(self, read, exc):
        read.status = Scan.Status.FAILED
        for exception_type, code, http_status in FAILURES:
            if isinstance(exc, exception_type):
                read.error_code = code
                read.error_message = str(exc) or code.label
                return http_status

        logger.exception("Vision read failed for read %s", read.pk)
        read.error_code = VisionRead.Error.READ_FAILED
        read.error_message = "Reading the document failed unexpectedly."
        return status.HTTP_500_INTERNAL_SERVER_ERROR


@api_view(["POST"])
def wake_reader(request, name):
    """Boot a sleeping endpoint so the user's upload does not pay for it.

    The frontend fires this the moment a reader is selected. It never fails the
    caller: not waking is a slower first read, not an error.
    """
    if name not in READER_NAMES:
        return Response(
            {"error": "unknown_reader", "message": "No reader named {!r}.".format(name)},
            status=status.HTTP_404_NOT_FOUND,
        )

    available, reason = reader_status(name)
    if not available:
        return Response(
            {"warming": False, "available": False, "message": reason},
            status=status.HTTP_200_OK,
        )

    result = get_reader(name).wake()
    return Response({
        "warming": True,
        "available": True,
        "woke": result["woke"],
        # Surfaced now so a misconfigured key is visible while files are still
        # being chosen, instead of as a failed upload a minute later.
        "key_rejected": result["key_rejected"],
        "message": result["message"],
    })


def default_reader():
    """The reader used when a request does not name one."""
    configured = getattr(settings, "OCR_DEFAULT_ENGINE", "")
    if configured in READER_NAMES:
        return configured
    return READER_NAMES[0]


def _stamp_endpoint(read, reader_name):
    """Record which deployment answered — host and model name, never the key."""
    try:
        reader = get_reader(reader_name)
    except ReaderUnavailable:
        return
    read.endpoint_host = reader.host()
    read.model_name = reader.model_name()


class _EmptyResult(object):
    fields = {}
    pages = []
    mrz = None


def _empty_result():
    """Stand-in so a read that failed before producing anything still persists."""
    return _EmptyResult()
