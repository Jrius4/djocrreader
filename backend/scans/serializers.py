from rest_framework import serializers

from .models import Scan

MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB


class ScanCreateSerializer(serializers.ModelSerializer):
    document_type = serializers.ChoiceField(
        choices=[Scan.DocumentType.NATIONAL_ID, Scan.DocumentType.DRIVERS_LICENSE]
    )

    class Meta:
        model = Scan
        fields = ["id", "image", "document_type"]
        read_only_fields = ["id"]

    def validate_image(self, image):
        if image.size > MAX_UPLOAD_SIZE_BYTES:
            raise serializers.ValidationError(
                f"Image must be smaller than {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB."
            )
        return image


class ScanDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "image",
            "extracted_fields",
            "raw_ocr_text",
            "overall_confidence",
            "error_message",
            "processing_time_ms",
            "created_at",
        ]


class ScanListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "image",
            "overall_confidence",
            "created_at",
        ]
