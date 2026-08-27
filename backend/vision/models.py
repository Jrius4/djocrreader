"""Storage for vision-language document reads.

Deliberately relational rather than a JSON blob per read — the scans app
learned that lesson already (see migration 0006_drop_json_blobs): values you
cannot query are values nobody audits.

Choices are borrowed from scans.models rather than restated. A document type
means the same thing whichever pipeline reads it, and two drifting copies of
that list would be a bug waiting to happen.
"""
from django.db import models

from scans.models import MatchQuality, Scan, Side


class VisionRead(models.Model):
    """One document read end to end by a vision-language model."""

    class Reader(models.TextChoices):
        GLM = "glm", "GLM-OCR"
        OLLAMA = "ollama", "Ollama"

    class Error(models.TextChoices):
        READER_UNAVAILABLE = "reader_unavailable", "Reader not configured"
        READER_UNAUTHORIZED = "reader_unauthorized", "Endpoint refused the API key"
        READER_ASLEEP = "reader_asleep", "Endpoint did not wake"
        READER_TIMEOUT = "reader_timeout", "Model timed out"
        READER_REJECTED = "reader_rejected", "Model rejected the request"
        INVALID_DOCUMENT = "invalid_document", "Unreadable document"
        TOO_MANY_PAGES = "too_many_pages", "Document exceeds the page limit"
        READ_FAILED = "read_failed", "Read failed unexpectedly"

    # The front is required and authoritative; the back is optional, matching
    # Scan's contract so the upload form behaves identically either way.
    file = models.FileField(upload_to="reads/%Y/%m/%d/")
    back_file = models.FileField(
        upload_to="reads/%Y/%m/%d/", blank=True, null=True
    )
    document_type = models.CharField(
        max_length=32,
        choices=Scan.DocumentType.choices,
        default=Scan.DocumentType.UNKNOWN,
    )
    reader = models.CharField(
        max_length=32, choices=Reader.choices, default=Reader.GLM
    )
    model_name = models.CharField(max_length=64, blank=True)
    # Host only, never a URL carrying credentials. The bearer token is the one
    # thing protecting the endpoint and it does not belong in a database row.
    endpoint_host = models.CharField(max_length=255, blank=True)

    status = models.CharField(
        max_length=32, choices=Scan.Status.choices, default=Scan.Status.PENDING
    )
    overall_confidence = models.FloatField(null=True, blank=True)
    processing_time_ms = models.IntegerField(null=True, blank=True)
    prompt_tokens = models.IntegerField(default=0)
    completion_tokens = models.IntegerField(default=0)
    error_code = models.CharField(
        max_length=32, choices=Error.choices, blank=True
    )
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return "Read #{} ({} via {}, {})".format(
            self.pk, self.document_type, self.reader, self.status
        )


class VisionPage(models.Model):
    """One image sent to the model — one side, one page.

    `raw_markdown` is the model's answer byte for byte. Everything downstream
    is derived from it, so keeping it makes every extraction reproducible
    without paying for the GPU call again.
    """

    read = models.ForeignKey(
        VisionRead, related_name="pages", on_delete=models.CASCADE
    )
    side = models.CharField(max_length=16, choices=Side.choices)
    page_number = models.PositiveIntegerField(default=1)
    raw_markdown = models.TextField(blank=True)
    text = models.TextField(blank=True)
    latency_ms = models.IntegerField(null=True, blank=True)

    class Meta:
        # Pages are written front-first, so insertion order is display order.
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["read", "side", "page_number"],
                name="unique_page_per_read_side_page",
            )
        ]

    def __str__(self):
        return "Read #{} {} p{}".format(self.read_id, self.side, self.page_number)


class VisionField(models.Model):
    """One field of interest, with how it was found.

    Same keys as scans.ScanField so the frontend renders either source through
    one set of document specs. `matched_by` is the interesting column: it can
    reach tiers the classical pipeline cannot.
    """

    read = models.ForeignKey(
        VisionRead, related_name="fields", on_delete=models.CASCADE
    )
    key = models.CharField(max_length=64)
    value = models.TextField(blank=True, null=True)
    confidence = models.FloatField(default=0.0)
    matched_by = models.CharField(
        max_length=16, choices=MatchQuality.choices, blank=True, null=True
    )
    side = models.CharField(
        max_length=16, choices=Side.choices, blank=True, null=True
    )
    # The printed value contradicts a check-digit-verified MRZ value. Worth
    # showing: it means a misread, or a document whose face and MRZ disagree.
    disagrees_with_mrz = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["read", "key"], name="unique_field_per_read"
            )
        ]
        indexes = [
            models.Index(fields=["key", "value"], name="visionfield_key_value_idx"),
            models.Index(fields=["key", "matched_by"], name="visionfield_key_match_idx"),
        ]

    def __str__(self):
        return "Read #{} {}={!r}".format(self.read_id, self.key, self.value)


class MrzRecord(models.Model):
    """The machine-readable zone found on a document, and whether it checks out.

    Stored per check digit rather than as one boolean: knowing *which* check
    failed is the difference between "we misread two characters of the document
    number" and "this zone is not consistent at all".
    """

    class Format(models.TextChoices):
        TD1 = "td1", "TD1 (identity card)"
        TD3 = "td3", "TD3 (passport)"

    read = models.OneToOneField(
        VisionRead, related_name="mrz", on_delete=models.CASCADE
    )
    format = models.CharField(max_length=8, choices=Format.choices)
    lines = models.TextField(help_text="The zone as read, one line per row.")
    document_number = models.CharField(max_length=64, blank=True)
    document_number_valid = models.BooleanField(default=False)
    birth_date_valid = models.BooleanField(default=False)
    expiry_date_valid = models.BooleanField(default=False)
    composite_valid = models.BooleanField(default=False)

    class Meta:
        verbose_name = "MRZ record"
        verbose_name_plural = "MRZ records"

    @property
    def is_valid(self):
        return all([
            self.document_number_valid,
            self.birth_date_valid,
            self.expiry_date_valid,
            self.composite_valid,
        ])

    def __str__(self):
        return "Read #{} {} ({})".format(
            self.read_id, self.format, "valid" if self.is_valid else "unverified"
        )
