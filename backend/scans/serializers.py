import os

from PIL import Image, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.reverse import reverse

from .models import Scan
from .ocr.merge import combine_raw_text
from .ocr.pdf import PdfRenderError, validate_pdf_bytes

MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_IMAGE_PIXELS = 25_000_000

# Scan.file is a plain FileField, so Pillow no longer rejects non-images for
# us — this allowlist is the only thing standing between a caller and the OCR
# pipeline. Kept in sync with the frontend dropzone's `accept` attribute.
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"}
ALLOWED_EXTENSIONS = IMAGE_EXTENSIONS | {"pdf"}
IMAGE_FORMATS = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
    "bmp": "BMP",
    "tif": "TIFF",
    "tiff": "TIFF",
}


def _validate_pdf(uploaded):
    try:
        validate_pdf_bytes(uploaded.read())
    except PdfRenderError as exc:
        raise serializers.ValidationError(str(exc)) from exc
    finally:
        uploaded.seek(0)


def _validate_image(uploaded, extension):
    try:
        image = Image.open(uploaded)
        if image.format != IMAGE_FORMATS[extension]:
            raise serializers.ValidationError(
                "File contents do not match the filename extension."
            )
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise serializers.ValidationError(
                "Image dimensions are too large for safe processing."
            )
        image.verify()
    except serializers.ValidationError:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
        raise serializers.ValidationError(
            "Uploaded file is not a readable image."
        ) from exc
    finally:
        uploaded.seek(0)


def validate_upload(uploaded):
    """Size and type rules for any uploaded side. Shared by front and back."""
    if uploaded.size > MAX_UPLOAD_SIZE_BYTES:
        raise serializers.ValidationError(
            f"File must be smaller than {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB."
        )

    extension = os.path.splitext(uploaded.name)[1].lstrip(".").lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise serializers.ValidationError(
            f"Unsupported file type '{extension or uploaded.name}'. "
            f"Accepted types: {allowed}."
        )
    if extension == "pdf":
        _validate_pdf(uploaded)
    else:
        _validate_image(uploaded, extension)
    return uploaded


class ScanCreateSerializer(serializers.ModelSerializer):
    document_type = serializers.ChoiceField(
        choices=[Scan.DocumentType.NATIONAL_ID, Scan.DocumentType.DRIVERS_LICENSE]
    )
    # The back is optional — the front alone is often enough.
    back_file = serializers.FileField(required=False, allow_null=True)

    class Meta:
        model = Scan
        fields = ["id", "file", "back_file", "document_type"]
        read_only_fields = ["id"]

    def validate_file(self, uploaded):
        return validate_upload(uploaded)

    def validate_back_file(self, uploaded):
        return validate_upload(uploaded) if uploaded else uploaded


class ScanDetailSerializer(serializers.ModelSerializer):
    """Derives the wire shape from the stored rows.

    `extracted_fields` and `raw_ocr_text` used to be columns on Scan. They are
    now built from ScanField and ScanReading so there is a single source of
    truth, while the API contract stays byte-identical for clients.
    """

    extracted_fields = serializers.SerializerMethodField()
    raw_ocr_text = serializers.SerializerMethodField()
    file = serializers.SerializerMethodField()
    back_file = serializers.SerializerMethodField()

    def _file_url(self, scan, url_name):
        return reverse(
            url_name,
            kwargs={"pk": scan.pk},
            request=self.context.get("request"),
        )

    def get_file(self, scan):
        return self._file_url(scan, "scan-front-file")

    def get_back_file(self, scan):
        if not scan.back_file:
            return None
        return self._file_url(scan, "scan-back-file")

    def get_extracted_fields(self, scan):
        return {
            field.key: {
                "value": field.value,
                "confidence": field.confidence,
                "matched_by": field.matched_by,
                "side": field.side,
            }
            for field in scan.fields.all()
        }

    def get_raw_ocr_text(self, scan):
        readings = list(scan.readings.all())
        multipage = {}
        for reading in readings:
            multipage[reading.side] = multipage.get(reading.side, 0) + 1

        def label(reading):
            if multipage.get(reading.side, 0) > 1:
                return f"{reading.side.title()} p{reading.page_number}"
            return reading.side.title()

        return combine_raw_text([(label(r), r.text) for r in readings])

    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "file",
            "back_file",
            "extracted_fields",
            "raw_ocr_text",
            "overall_confidence",
            "error_message",
            "processing_time_ms",
            "created_at",
        ]


class ScanListSerializer(serializers.ModelSerializer):
    file = serializers.SerializerMethodField()
    back_file = serializers.SerializerMethodField()

    def _file_url(self, scan, url_name):
        return reverse(
            url_name,
            kwargs={"pk": scan.pk},
            request=self.context.get("request"),
        )

    def get_file(self, scan):
        return self._file_url(scan, "scan-front-file")

    def get_back_file(self, scan):
        if not scan.back_file:
            return None
        return self._file_url(scan, "scan-back-file")

    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "file",
            "back_file",
            "overall_confidence",
            "created_at",
        ]
