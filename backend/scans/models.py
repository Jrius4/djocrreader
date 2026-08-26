from django.conf import settings
from django.db import models


class Side(models.TextChoices):
    FRONT = "front", "Front"
    BACK = "back", "Back"


class MatchQuality(models.TextChoices):
    KEYWORD = "keyword", "Keyword"
    PATTERN = "pattern", "Pattern"


class Scan(models.Model):
    class DocumentType(models.TextChoices):
        NATIONAL_ID = "national_id", "National ID"
        DRIVERS_LICENSE = "drivers_license", "Driver's License"
        UNKNOWN = "unknown", "Unknown"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        LOW_CONFIDENCE = "low_confidence", "Low Confidence"
        FAILED = "failed", "Failed"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="scans",
        on_delete=models.CASCADE,
        blank=True,
        null=True,
    )
    # `file` is the front — the required, authoritative face of the
    # document. The back is optional: many documents carry everything
    # needed on the front alone.
    file = models.FileField(upload_to="scans/%Y/%m/%d/")
    back_file = models.FileField(
        upload_to="scans/%Y/%m/%d/", blank=True, null=True
    )
    document_type = models.CharField(
        max_length=32, choices=DocumentType.choices, default=DocumentType.UNKNOWN
    )
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.PENDING
    )
    overall_confidence = models.FloatField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    processing_time_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Scan #{self.pk} ({self.document_type}, {self.status})"


class ScanReading(models.Model):
    """The raw OCR text of one image — one side, one page.

    A document can produce several of these: two sides, and either side may
    itself be a multi-page PDF. Keeping them apart preserves which text came
    from where, instead of flattening everything into one blob.
    """

    scan = models.ForeignKey(Scan, related_name="readings", on_delete=models.CASCADE)
    side = models.CharField(max_length=16, choices=Side.choices)
    page_number = models.PositiveIntegerField(default=1)
    text = models.TextField(blank=True)

    class Meta:
        # Readings are written front-first, so insertion order is display order.
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["scan", "side", "page_number"],
                name="unique_reading_per_scan_side_page",
            )
        ]

    def __str__(self):
        return f"Scan #{self.scan_id} {self.side} p{self.page_number}"


class ScanField(models.Model):
    """One field of interest extracted from a document.

    This is the queryable form of a reading: one row per field per scan, so
    values can be looked up, aggregated, and audited without unpacking JSON.
    """

    scan = models.ForeignKey(Scan, related_name="fields", on_delete=models.CASCADE)
    key = models.CharField(max_length=64)
    value = models.TextField(blank=True, null=True)
    confidence = models.FloatField(default=0.0)
    # Null when the field was not found at all.
    matched_by = models.CharField(
        max_length=16, choices=MatchQuality.choices, blank=True, null=True
    )
    side = models.CharField(
        max_length=16, choices=Side.choices, blank=True, null=True
    )

    class Meta:
        # Parser order, which is the order the fields appear on the document.
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["scan", "key"], name="unique_field_per_scan"
            )
        ]
        indexes = [
            # Supports "which scans mention this ID number?"
            models.Index(fields=["key", "value"], name="scanfield_key_value_idx"),
            # Supports "how often is this field found, and how well?"
            models.Index(fields=["key", "matched_by"], name="scanfield_key_match_idx"),
        ]

    def __str__(self):
        return f"Scan #{self.scan_id} {self.key}={self.value!r}"
