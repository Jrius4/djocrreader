"""Score stored readings against ground truth, per engine.

Usage:
    manage.py evaluate
    manage.py evaluate --engine paddle
    manage.py evaluate --compare
    manage.py evaluate --source kenya --verbose
"""
from django.core.management.base import BaseCommand

from scans.evaluation import (
    CORRECT_ABSENT,
    EXACT,
    MISSED,
    NORMALIZED,
    SPURIOUS,
    WRONG,
    compare,
    summarize,
)
from scans.models import ExtractionRun, GroundTruth
from scans.ocr.engines import ENGINE_NAMES, PRIMARY_ENGINE

COLUMNS = [
    ("exact", EXACT),
    ("norm", NORMALIZED),
    ("absent", CORRECT_ABSENT),
    ("missed", MISSED),
    ("wrong", WRONG),
    ("spurious", SPURIOUS),
]
BAD = {MISSED, WRONG, SPURIOUS}


class Command(BaseCommand):
    help = "Score extracted fields against human-verified ground truth."

    def add_arguments(self, parser):
        parser.add_argument("--document-type", dest="document_type")
        parser.add_argument("--scan", type=int, dest="scan_id")
        parser.add_argument("--engine", choices=ENGINE_NAMES)
        parser.add_argument(
            "--compare",
            action="store_true",
            help="Print every engine side by side instead of one table.",
        )
        parser.add_argument(
            "--source",
            help="Only scans whose filename contains this, e.g. --source kenya",
        )
        parser.add_argument(
            "--verbose", action="store_true", help="List each incorrect field."
        )

    def handle(self, *args, **options):
        runs = ExtractionRun.objects.filter(
            scan__in=GroundTruth.objects.values("scan_id")
        ).select_related("scan").prefetch_related("fields", "scan__ground_truth")

        if options.get("document_type"):
            runs = runs.filter(scan__document_type=options["document_type"])
        if options.get("scan_id"):
            runs = runs.filter(scan_id=options["scan_id"])
        if options.get("source"):
            runs = runs.filter(scan__file__icontains=options["source"])
        if options.get("engine"):
            runs = runs.filter(engine=options["engine"])

        runs = list(runs)
        if not runs:
            self.stdout.write(
                self.style.WARNING(
                    "Nothing to score. Load labels with `import_ground_truth`, "
                    "and make sure the engine has been run (`reextract`)."
                )
            )
            return

        if options["compare"]:
            # Comparing engines over different document sets is not a
            # comparison. Restrict to the intersection so every engine is
            # scored on identical input.
            per_engine_scans = {}
            for run in runs:
                per_engine_scans.setdefault(run.engine, set()).add(run.scan_id)
            shared = set.intersection(*per_engine_scans.values()) if per_engine_scans else set()
            dropped = {len(v - shared) for v in per_engine_scans.values()}
            runs = [r for r in runs if r.scan_id in shared]
            if any(dropped):
                self.stdout.write(
                    self.style.WARNING(
                        f"Comparing the {len(shared)} document(s) every engine has "
                        f"read; {max(dropped)} scanned by only some engines were "
                        "excluded. Run `reextract` for the missing engine to widen it."
                    )
                )

        by_engine = {}
        failures = []
        for run in runs:
            read = {f.key: f.value for f in run.fields.all()}
            bucket = by_engine.setdefault(run.engine, {"rows": [], "ms": []})
            if run.processing_time_ms is not None:
                bucket["ms"].append(run.processing_time_ms)
            for truth in run.scan.ground_truth.all():
                outcome = compare(truth.key, read.get(truth.key), truth.value)
                bucket["rows"].append((truth.key, outcome))
                if outcome in BAD:
                    failures.append(
                        (run.engine, run.scan_id, truth.key, outcome,
                         read.get(truth.key), truth.value)
                    )

        if options["compare"] and len(by_engine) > 1:
            self._print_comparison(by_engine)
        else:
            for engine, bucket in sorted(by_engine.items()):
                self._print_table(engine, summarize(bucket["rows"]), bucket["ms"])

        if options.get("verbose") and failures:
            self.stdout.write("\nIncorrect fields:")
            for engine, scan_id, key, outcome, got, want in failures:
                self.stdout.write(
                    f"  {engine:10}#{scan_id:<5}{key:16}{outcome:10}"
                    f"got={str(got)[:22]!r:26}want={str(want)[:22]!r}"
                )

    def _print_table(self, engine, report, durations):
        overall = report.pop("__all__")
        header = f"{'field':18}{'n':>4}" + "".join(f"{h:>10}" for h, _ in COLUMNS)
        width = len(header) + 11

        mean = sum(durations) / len(durations) if durations else 0
        self.stdout.write(f"\n{engine}  —  mean {mean:.0f} ms/document\n")
        self.stdout.write(header + f"{'accuracy':>11}")
        self.stdout.write("-" * width)

        for key in sorted(report, key=lambda k: report[k]["accuracy"]):
            stats = report[key]
            line = f"{key:18}{stats['n']:>4}" + "".join(
                f"{stats[o]:>10}" for _, o in COLUMNS
            )
            self.stdout.write(line + f"{stats['accuracy']:>10.0%}")

        self.stdout.write("-" * width)
        line = f"{'ALL':18}{overall['n']:>4}" + "".join(
            f"{overall[o]:>10}" for _, o in COLUMNS
        )
        style = self.style.SUCCESS if overall["accuracy"] >= 0.9 else self.style.ERROR
        self.stdout.write(style(line + f"{overall['accuracy']:>10.0%}"))

        if overall[SPURIOUS]:
            self.stdout.write(
                self.style.WARNING(
                    f"  {overall[SPURIOUS]} spurious value(s) — a field was read "
                    "that is not on the document."
                )
            )

    def _print_comparison(self, by_engine):
        """Per-field accuracy for every engine, side by side."""
        engines = sorted(by_engine)
        reports = {e: summarize(by_engine[e]["rows"]) for e in engines}
        keys = sorted({k for r in reports.values() for k in r} - {"__all__"})

        base = PRIMARY_ENGINE if PRIMARY_ENGINE in engines else engines[0]
        others = [e for e in engines if e != base]
        delta_label = f"{others[0]} - {base}" if others else "delta"
        delta_width = max(len(delta_label) + 2, 16)

        header = f"{'field':18}" + "".join(f"{e:>14}" for e in engines)
        self.stdout.write("\nPer-field accuracy by engine\n")
        self.stdout.write(header + f"{delta_label:>{delta_width}}")
        self.stdout.write("-" * (len(header) + delta_width))
        for key in keys:
            cells, values = "", {}
            for engine in engines:
                stats = reports[engine].get(key)
                values[engine] = stats["accuracy"] if stats else None
                cells += f"{(f'{values[engine]:.0%}' if stats else '—'):>14}"
            delta = ""
            if others and values[base] is not None:
                other = values[others[0]]
                if other is not None:
                    delta = f"{(other - values[base]) * 100:+.0f}pp"
            self.stdout.write(f"{key:18}{cells}{delta:>{delta_width}}")

        self.stdout.write("-" * (len(header) + delta_width))
        cells = ""
        for engine in engines:
            cells += f"{reports[engine]['__all__']['accuracy']:>13.0%} "
        self.stdout.write(self.style.SUCCESS(f"{'ALL':18}{cells}"))

        cells = ""
        for engine in engines:
            ms = by_engine[engine]["ms"]
            cells += f"{(sum(ms) / len(ms) if ms else 0):>12.0f}ms "
        self.stdout.write(f"{'mean time':18}{cells}")
