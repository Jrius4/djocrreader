"""Recompute each run's confidence and status from its stored fields.

The scoring formula will change as extractors are compared. Because the
readings live in ScanField rather than a JSON blob, the whole corpus can be
re-scored without re-running OCR.

Usage:
    manage.py rescore --dry-run
    manage.py rescore
"""
from django.core.management.base import BaseCommand

from scans.models import ExtractionRun, Scan
from scans.ocr.merge import overall_confidence
from scans.views import LOW_CONFIDENCE_THRESHOLD


class Command(BaseCommand):
    help = "Recompute confidence and status from stored ScanField rows."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        changed = []

        for run in ExtractionRun.objects.select_related("scan").prefetch_related("fields"):
            scan = run.scan
            rows = list(run.fields.all())
            if not rows:
                continue

            fields = {
                row.key: {
                    "value": row.value,
                    "confidence": row.confidence,
                    "matched_by": row.matched_by,
                }
                for row in rows
            }
            confidence = overall_confidence(fields)
            found_any = any(row.value for row in rows)
            status = (
                Scan.Status.SUCCESS
                if confidence >= LOW_CONFIDENCE_THRESHOLD and found_any
                else Scan.Status.LOW_CONFIDENCE
            )
            # A run that failed outright keeps its failure.
            if run.status == Scan.Status.FAILED:
                continue

            if (
                abs((run.overall_confidence or 0) - confidence) > 1e-9
                or run.status != status
            ):
                changed.append(
                    (scan.pk, run.engine, run.overall_confidence, confidence,
                     run.status, status)
                )
                if not dry_run:
                    run.overall_confidence = confidence
                    run.status = status
                    run.save(update_fields=["overall_confidence", "status"])
                    # Scan-level status mirrors the primary engine only.
                    if scan.primary_run() and scan.primary_run().pk == run.pk:
                        scan.status = status
                        scan.save(update_fields=["status"])

        if not changed:
            self.stdout.write("Nothing to change.")
            return

        self.stdout.write(f"{'scan':>6}  {'engine':<10}{'was':>18}  ->  {'now':>18}")
        for pk, engine, old_c, new_c, old_s, new_s in changed:
            demoted = old_s == "success" and new_s != "success"
            line = (
                f"{pk:>6}  {engine:<10}{old_s:>14} {old_c or 0:.2f}"
                f"  ->  {new_s:>14} {new_c:.2f}"
            )
            self.stdout.write(self.style.WARNING(line) if demoted else line)

        verb = "Would update" if dry_run else "Updated"
        self.stdout.write(self.style.SUCCESS(f"\n{verb} {len(changed)} run(s)."))
