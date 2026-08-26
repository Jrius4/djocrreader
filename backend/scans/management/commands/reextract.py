"""Re-read stored documents with a chosen OCR engine.

Reads the files already on disk, so every engine sees byte-identical input.
Re-uploading instead would compare engines *and* whatever differed between the
uploads, which is not a comparison at all.

Usage:
    manage.py reextract --engine paddle
    manage.py reextract --engine paddle --source kenya
    manage.py reextract --engine tesseract --force
"""
import time

from django.core.management.base import BaseCommand, CommandError

from scans.models import ExtractionRun, Scan
from scans.ocr.engines import ENGINE_NAMES, EngineUnavailable, get_engine
from scans.ocr.merge import overall_confidence
from scans.ocr.pdf import PdfRenderError
from scans.ocr.persistence import persist_run
from scans.ocr.pipeline import read_document
from scans.views import LOW_CONFIDENCE_THRESHOLD


class Command(BaseCommand):
    help = "Re-run an OCR engine over documents already stored."

    def add_arguments(self, parser):
        parser.add_argument("--engine", required=True, choices=ENGINE_NAMES)
        parser.add_argument("--source", help="Only scans whose filename contains this")
        parser.add_argument("--scan", type=int, dest="scan_id")
        parser.add_argument(
            "--force",
            action="store_true",
            help="Re-run even where this engine already has a result.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help=(
                "Stop after this many documents. PaddleOCR's memory grows as "
                "it runs and gets OOM-killed part-way through a large sweep, "
                "so chunk it: repeat the command without --force and each "
                "fresh process picks up where the last one stopped."
            ),
        )

    def handle(self, *args, **options):
        engine_name = options["engine"]
        try:
            engine = get_engine(engine_name)
        except EngineUnavailable as exc:
            raise CommandError(
                f"{exc}\nPaddleOCR has no macOS x86_64 wheel; run this inside "
                f"the container: docker compose exec backend python manage.py "
                f"reextract --engine {engine_name}"
            )

        scans = Scan.objects.all()
        if options.get("source"):
            scans = scans.filter(file__icontains=options["source"])
        if options.get("scan_id"):
            scans = scans.filter(pk=options["scan_id"])

        version = getattr(engine, "version", lambda: "")()
        done = skipped = failed = 0
        durations = []

        limit = options.get("limit")

        for scan in scans:
            if limit is not None and done + failed >= limit:
                self.stdout.write(f"  stopping at --limit {limit}")
                break

            existing = scan.runs.filter(engine=engine_name).first()
            if existing and not options["force"]:
                skipped += 1
                continue

            run = existing or ExtractionRun(scan=scan, engine=engine_name)
            run.engine_version = version
            run.error_message = ""
            run.save()

            started = time.monotonic()
            fields, readings = {}, []
            try:
                sides = [("front", scan.file)]
                if scan.back_file:
                    sides.append(("back", scan.back_file))
                for _, handle in sides:
                    handle.open("rb")

                fields, readings = read_document(
                    sides, scan.document_type, engine=engine_name
                )
                confidence = overall_confidence(fields)
                found_any = any(f["value"] for f in fields.values())
                run.overall_confidence = confidence
                run.status = (
                    Scan.Status.SUCCESS
                    if confidence >= LOW_CONFIDENCE_THRESHOLD and found_any
                    else Scan.Status.LOW_CONFIDENCE
                )
                done += 1
            except (PdfRenderError, FileNotFoundError) as exc:
                run.status = Scan.Status.FAILED
                run.error_message = str(exc)
                failed += 1
            except Exception as exc:  # noqa: BLE001 - report, don't abort the sweep
                run.status = Scan.Status.FAILED
                run.error_message = f"{type(exc).__name__}: {exc}"
                failed += 1
            finally:
                elapsed = int((time.monotonic() - started) * 1000)
                run.processing_time_ms = elapsed
                durations.append(elapsed)
                persist_run(run, fields, readings)

            marker = self.style.ERROR("FAIL") if run.status == "failed" else "ok  "
            self.stdout.write(
                f"  scan #{scan.pk:<4}{marker}  {elapsed:>6} ms  "
                f"{(run.overall_confidence or 0):.2f}  {run.error_message[:40]}"
            )

        mean = sum(durations) / len(durations) if durations else 0
        self.stdout.write(
            self.style.SUCCESS(
                f"\n{engine_name} ({version or 'unknown version'}): "
                f"{done} read, {failed} failed, {skipped} skipped "
                f"(--force to redo), mean {mean:.0f} ms/document"
            )
        )
