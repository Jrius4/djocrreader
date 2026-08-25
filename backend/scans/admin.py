from django.contrib import admin

from .models import Scan


@admin.register(Scan)
class ScanAdmin(admin.ModelAdmin):
    list_display = ["id", "document_type", "status", "overall_confidence", "created_at"]
    list_filter = ["document_type", "status"]
    readonly_fields = [
        "extracted_fields",
        "raw_ocr_text",
        "overall_confidence",
        "processing_time_ms",
        "created_at",
    ]
