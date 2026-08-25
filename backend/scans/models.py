from django.db import models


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

    image = models.ImageField(upload_to="scans/%Y/%m/%d/")
    document_type = models.CharField(
        max_length=32, choices=DocumentType.choices, default=DocumentType.UNKNOWN
    )
    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.PENDING
    )
    extracted_fields = models.JSONField(default=dict, blank=True)
    raw_ocr_text = models.TextField(blank=True)
    overall_confidence = models.FloatField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    processing_time_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Scan #{self.pk} ({self.document_type}, {self.status})"
