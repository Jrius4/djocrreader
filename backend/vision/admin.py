from django.contrib import admin

from .models import MrzRecord, VisionField, VisionPage, VisionRead


class VisionFieldInline(admin.TabularInline):
    model = VisionField
    extra = 0
    readonly_fields = ["key", "value", "confidence", "matched_by", "side",
                       "disagrees_with_mrz"]


class VisionPageInline(admin.TabularInline):
    model = VisionPage
    extra = 0
    readonly_fields = ["side", "page_number", "latency_ms", "raw_markdown", "text"]


@admin.register(VisionRead)
class VisionReadAdmin(admin.ModelAdmin):
    list_display = ["id", "document_type", "reader", "status",
                    "overall_confidence", "processing_time_ms", "created_at"]
    list_filter = ["reader", "status", "document_type"]
    inlines = [VisionFieldInline, VisionPageInline]


@admin.register(MrzRecord)
class MrzRecordAdmin(admin.ModelAdmin):
    list_display = ["read", "format", "document_number", "is_valid"]
    list_filter = ["format", "composite_valid"]
