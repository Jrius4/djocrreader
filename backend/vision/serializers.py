"""Wire shapes for vision reads.

The detail shape is a deliberate **superset of ScanDetailSerializer's**: same
keys, same meanings, plus the things only a vision reader can produce (raw
markdown, an MRZ block, per-field MRZ disagreement). That is what lets one
React result panel render either pipeline instead of forking into two.
"""
from rest_framework import serializers

from scans.models import Scan
from scans.ocr.merge import combine_raw_text
from scans.serializers import validate_upload

from .models import VisionRead
from .readers import READER_NAMES


class VisionReadCreateSerializer(serializers.ModelSerializer):
    document_type = serializers.ChoiceField(
        choices=[Scan.DocumentType.NATIONAL_ID, Scan.DocumentType.DRIVERS_LICENSE]
    )
    reader = serializers.ChoiceField(choices=READER_NAMES, required=False)
    back_file = serializers.FileField(required=False, allow_null=True)

    class Meta:
        model = VisionRead
        fields = ["id", "file", "back_file", "document_type", "reader"]
        read_only_fields = ["id"]

    # Size and type rules are the scans app's, reused rather than restated —
    # two copies of an allowlist is one copy too many.
    def validate_file(self, uploaded):
        return validate_upload(uploaded)

    def validate_back_file(self, uploaded):
        return validate_upload(uploaded) if uploaded else uploaded


class MrzSerializer(serializers.Serializer):
    format = serializers.CharField()
    lines = serializers.SerializerMethodField()
    document_number = serializers.CharField()
    is_valid = serializers.BooleanField()
    checks = serializers.SerializerMethodField()

    def get_lines(self, record):
        return [line for line in record.lines.splitlines() if line]

    def get_checks(self, record):
        """One entry per check digit, so the UI can show which one failed."""
        return {
            "document_number": record.document_number_valid,
            "date_of_birth": record.birth_date_valid,
            "expiry_date": record.expiry_date_valid,
            "composite": record.composite_valid,
        }


class VisionReadDetailSerializer(serializers.ModelSerializer):
    engine = serializers.CharField(source="reader", read_only=True)
    extracted_fields = serializers.SerializerMethodField()
    raw_ocr_text = serializers.SerializerMethodField()
    raw_markdown = serializers.SerializerMethodField()
    mrz = serializers.SerializerMethodField()

    def get_extracted_fields(self, read):
        return {
            field.key: {
                "value": field.value,
                "confidence": field.confidence,
                "matched_by": field.matched_by,
                "side": field.side,
                "disagrees_with_mrz": field.disagrees_with_mrz,
            }
            for field in read.fields.all()
        }

    def get_raw_ocr_text(self, read):
        return combine_raw_text(
            [(self._label(read, page), page.text) for page in read.pages.all()]
        )

    def get_raw_markdown(self, read):
        """The model's answer verbatim, per page. Nothing derived."""
        return [
            {
                "label": self._label(read, page),
                "side": page.side,
                "page_number": page.page_number,
                "markdown": page.raw_markdown,
            }
            for page in read.pages.all()
        ]

    def get_mrz(self, read):
        record = getattr(read, "mrz", None)
        return MrzSerializer(record).data if record else None

    def _label(self, read, page):
        """"Front" — or "Front p2" when that side is a multi-page PDF."""
        per_side = {}
        for other in read.pages.all():
            per_side[other.side] = per_side.get(other.side, 0) + 1
        if per_side.get(page.side, 0) > 1:
            return "{} p{}".format(page.side.title(), page.page_number)
        return page.side.title()

    class Meta:
        model = VisionRead
        fields = [
            "id",
            "document_type",
            "status",
            "engine",
            "model_name",
            "file",
            "back_file",
            "extracted_fields",
            "raw_ocr_text",
            "raw_markdown",
            "mrz",
            "overall_confidence",
            "error_code",
            "error_message",
            "processing_time_ms",
            "prompt_tokens",
            "completion_tokens",
            "created_at",
        ]


class VisionReadListSerializer(serializers.ModelSerializer):
    engine = serializers.CharField(source="reader", read_only=True)

    class Meta:
        model = VisionRead
        fields = [
            "id",
            "document_type",
            "status",
            "engine",
            "file",
            "back_file",
            "overall_confidence",
            "created_at",
        ]
