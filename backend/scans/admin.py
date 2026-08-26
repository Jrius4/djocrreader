from django.contrib import admin

from .models import Scan, ScanField, ScanReading


class ScanFieldInline(admin.TabularInline):
    model = ScanField
    extra = 0
    can_delete = False
    fields = ["key", "value", "confidence", "matched_by", "side"]
    readonly_fields = fields


class ScanReadingInline(admin.TabularInline):
    model = ScanReading
    extra = 0
    can_delete = False
    fields = ["side", "page_number", "text"]
    readonly_fields = fields


@admin.register(Scan)
class ScanAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "owner",
        "document_type",
        "status",
        "overall_confidence",
        "has_back",
        "created_at",
    ]
    list_filter = ["document_type", "status", "created_at", "owner"]
    readonly_fields = ["overall_confidence", "processing_time_ms", "created_at"]
    inlines = [ScanFieldInline, ScanReadingInline]

    @admin.display(boolean=True, description="Back")
    def has_back(self, scan):
        return bool(scan.back_file)


@admin.register(ScanField)
class ScanFieldAdmin(admin.ModelAdmin):
    """Browsable on its own so fields can be searched across every scan."""

    list_display = ["scan", "key", "value", "confidence", "matched_by", "side"]
    list_filter = ["key", "matched_by", "side", "scan__document_type"]
    search_fields = ["value", "key"]
    list_select_related = ["scan"]


@admin.register(ScanReading)
class ScanReadingAdmin(admin.ModelAdmin):
    list_display = ["scan", "side", "page_number"]
    list_filter = ["side"]
    search_fields = ["text"]
    list_select_related = ["scan"]
