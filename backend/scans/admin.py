from django.contrib import admin

from .models import ExtractionRun, GroundTruth, Scan, ScanField, ScanReading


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


class GroundTruthInline(admin.TabularInline):
    model = GroundTruth
    extra = 0
    fields = ["key", "value", "note"]


class ExtractionRunInline(admin.TabularInline):
    """Runs are listed on the scan; their fields live on the run itself."""

    model = ExtractionRun
    extra = 0
    can_delete = False
    fields = ["engine", "status", "overall_confidence", "processing_time_ms", "created_at"]
    readonly_fields = fields
    show_change_link = True


@admin.register(Scan)
class ScanAdmin(admin.ModelAdmin):
    list_display = ["id", "document_type", "status", "engines_run", "has_back", "created_at"]
    list_filter = ["document_type", "status", "created_at"]
    readonly_fields = ["created_at"]
    inlines = [ExtractionRunInline, GroundTruthInline]

    @admin.display(boolean=True, description="Back")
    def has_back(self, scan):
        return bool(scan.back_file)

    @admin.display(description="Engines")
    def engines_run(self, scan):
        return ", ".join(sorted(r.engine for r in scan.runs.all())) or "—"


@admin.register(ExtractionRun)
class ExtractionRunAdmin(admin.ModelAdmin):
    """One engine's attempt at one document — where its output actually lives."""

    list_display = [
        "id", "scan", "engine", "status", "overall_confidence",
        "processing_time_ms", "created_at",
    ]
    list_filter = ["engine", "status", "scan__document_type"]
    list_select_related = ["scan"]
    inlines = [ScanFieldInline, ScanReadingInline]


@admin.register(ScanField)
class ScanFieldAdmin(admin.ModelAdmin):
    """Browsable on its own so fields can be searched across every scan."""

    list_display = ["run", "engine", "key", "value", "confidence", "matched_by", "side"]
    list_filter = ["key", "matched_by", "side", "run__engine", "run__scan__document_type"]
    search_fields = ["value", "key"]
    list_select_related = ["run", "run__scan"]

    @admin.display(description="Engine", ordering="run__engine")
    def engine(self, field):
        return field.run.engine


@admin.register(ScanReading)
class ScanReadingAdmin(admin.ModelAdmin):
    list_display = ["run", "side", "page_number"]
    list_filter = ["side", "run__engine"]
    search_fields = ["text"]
    list_select_related = ["run"]


@admin.register(GroundTruth)
class GroundTruthAdmin(admin.ModelAdmin):
    """Where humans record what a document actually says."""

    list_display = ["scan", "key", "value", "verified_by", "verified_at"]
    list_filter = ["key", "verified_by", "scan__document_type"]
    search_fields = ["value", "key", "note"]
    list_select_related = ["scan"]
