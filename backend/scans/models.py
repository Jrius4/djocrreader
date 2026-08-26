from django.db import models

from .ocr.engines import PRIMARY_ENGINE


class Side(models.TextChoices):
    FRONT = "front", "Front"
    BACK = "back", "Back"


class MatchQuality(models.TextChoices):
    """How a value was found, weakest to strongest.

    Shared with the vision app deliberately: one vocabulary means the frontend
    renders provenance the same way whichever pipeline read the document. The
    ranking these names imply lives in ocr/merge.py.
    """

    PATTERN = "pattern", "Pattern"
    KEYWORD = "keyword", "Keyword"
    LABEL = "label", "Label"
    # The only tier backed by evidence rather than proximity: an ICAO check
    # digit passed. See vision/extract/mrz.py.
    MRZ = "mrz", "MRZ (check digit verified)"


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
    # Confidence and timing belong to an ExtractionRun, not to the document;
    # the serializer derives them from primary_run(). Status and error_message
    # stay here because a document can fail before any engine runs at all.
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Scan #{self.pk} ({self.document_type}, {self.status})"

    def primary_run(self):
        """The run whose result the API reports for this scan.

        Other engines' runs exist alongside it for comparison; the API shows
        one so the contract stays stable.
        """
        runs = list(self.runs.all())
        for run in runs:
            if run.engine == PRIMARY_ENGINE:
                return run
        return runs[0] if runs else None


class ExtractionRun(models.Model):
    """One engine's attempt at reading one document.

    A scan can be read by several engines so their results can be compared on
    byte-identical input. Everything an engine produces — readings, fields,
    confidence, timing — hangs off the run rather than the scan, so results
    never blur together.
    """

    class Engine(models.TextChoices):
        TESSERACT = "tesseract", "Tesseract"
        PADDLE = "paddle", "PaddleOCR"

    scan = models.ForeignKey(Scan, related_name="runs", on_delete=models.CASCADE)
    engine = models.CharField(max_length=32, choices=Engine.choices)
    engine_version = models.CharField(max_length=64, blank=True)
    status = models.CharField(
        max_length=32, choices=Scan.Status.choices, default=Scan.Status.PENDING
    )
    overall_confidence = models.FloatField(null=True, blank=True)
    processing_time_ms = models.IntegerField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            # Re-running an engine replaces its previous result rather than
            # accumulating copies.
            models.UniqueConstraint(
                fields=["scan", "engine"], name="unique_run_per_scan_engine"
            )
        ]

    def __str__(self):
        return f"Scan #{self.scan_id} via {self.engine} ({self.status})"


class ScanReading(models.Model):
    """The raw OCR text of one image — one side, one page.

    A document can produce several of these: two sides, and either side may
    itself be a multi-page PDF. Keeping them apart preserves which text came
    from where, instead of flattening everything into one blob.
    """

    run = models.ForeignKey(
        "ExtractionRun", related_name="readings", on_delete=models.CASCADE
    )
    side = models.CharField(max_length=16, choices=Side.choices)
    page_number = models.PositiveIntegerField(default=1)
    text = models.TextField(blank=True)

    class Meta:
        # Readings are written front-first, so insertion order is display order.
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["run", "side", "page_number"],
                name="unique_reading_per_run_side_page",
            )
        ]

    def __str__(self):
        return f"Run #{self.run_id} {self.side} p{self.page_number}"


class ScanField(models.Model):
    """One field of interest extracted from a document.

    This is the queryable form of a reading: one row per field per scan, so
    values can be looked up, aggregated, and audited without unpacking JSON.
    """

    run = models.ForeignKey(
        "ExtractionRun", related_name="fields", on_delete=models.CASCADE
    )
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
                fields=["run", "key"], name="unique_field_per_run"
            )
        ]
        indexes = [
            # Supports "which scans mention this ID number?"
            models.Index(fields=["key", "value"], name="scanfield_key_value_idx"),
            # Supports "how often is this field found, and how well?"
            models.Index(fields=["key", "matched_by"], name="scanfield_key_match_idx"),
        ]

    def __str__(self):
        return f"Run #{self.run_id} {self.key}={self.value!r}"


class GroundTruth(models.Model):
    """A human-verified value for one field of one scan.

    The yardstick the extractors are measured against. Deliberately separate
    from ScanField: that table records what a machine *read*, this one records
    what is actually on the document. Comparing them is the whole evaluation.

    A field genuinely absent from a document is recorded with value="" (the
    correct answer is "nothing"), which is distinct from having no ground
    truth for it yet.
    """

    scan = models.ForeignKey(
        Scan, related_name="ground_truth", on_delete=models.CASCADE
    )
    key = models.CharField(max_length=64)
    value = models.TextField(
        blank=True, help_text="The correct value; blank means genuinely absent."
    )
    note = models.TextField(blank=True)
    verified_by = models.CharField(max_length=128, blank=True)
    verified_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "ground truth"
        constraints = [
            models.UniqueConstraint(
                fields=["scan", "key"], name="unique_ground_truth_per_scan"
            )
        ]

    def __str__(self):
        return f"Scan #{self.scan_id} {self.key}={self.value!r} (truth)"
