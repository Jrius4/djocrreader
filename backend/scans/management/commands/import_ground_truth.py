"""Load human-verified field values and attach them to matching scans.

Ground truth is keyed by *source filename* rather than scan id, because the
same document gets re-uploaded while testing and each upload is a new scan.
One label set should cover every copy.

Usage:
    manage.py import_ground_truth
    manage.py import_ground_truth --path some/other.json
"""
import json
import os
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from scans.models import GroundTruth, Scan

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "ground_truth.json"

# Django appends "_" plus 7 random characters when a filename already exists.
UPLOAD_SUFFIX = re.compile(r"_[A-Za-z0-9]{7}$")


def _base(file_name):
    """Reduce a stored upload path back to its original base filename."""
    stem = Path(os.path.basename(file_name)).stem
    return UPLOAD_SUFFIX.sub("", stem)


def source_key(scan):
    """The label key for a scan, covering both sides.

    A field absent from the front may be present on the back, so the truth
    depends on which sides were uploaded — not on the front alone. A
    two-sided scan is keyed "front+back".
    """
    key = _base(scan.file.name)
    if scan.back_file:
        key = f"{key}+{_base(scan.back_file.name)}"
    return key


class Command(BaseCommand):
    help = "Attach ground-truth values to scans by source filename."

    def add_arguments(self, parser):
        parser.add_argument("--path", default=str(DEFAULT_PATH))

    def handle(self, *args, **options):
        path = Path(options["path"])
        if not path.exists():
            raise CommandError(f"No ground-truth file at {path}")

        data = json.loads(path.read_text())
        labels = {k: v for k, v in data.items() if not k.startswith("_")}

        created = updated = 0
        matched_scans = 0
        unmatched = set()

        for scan in Scan.objects.all():
            key = source_key(scan)
            entry = labels.get(key)
            if entry is None:
                unmatched.add(key)
                continue

            # A licence uploaded under the wrong document_type would be scored
            # against fields it cannot have; skip rather than score nonsense.
            if entry["document_type"] != scan.document_type:
                self.stdout.write(
                    self.style.WARNING(
                        f"  scan #{scan.pk}: uploaded as {scan.document_type} but "
                        f"{key} is a {entry['document_type']} — skipped"
                    )
                )
                continue

            matched_scans += 1
            for field_key, value in entry["fields"].items():
                _, was_created = GroundTruth.objects.update_or_create(
                    scan=scan,
                    key=field_key,
                    defaults={
                        "value": value,
                        "note": entry.get("note", ""),
                        "verified_by": "fixture",
                    },
                )
                created += was_created
                updated += not was_created

        self.stdout.write(
            self.style.SUCCESS(
                f"Labelled {matched_scans} scan(s): {created} created, {updated} updated."
            )
        )
        if unmatched:
            self.stdout.write(
                f"No ground truth for: {', '.join(sorted(unmatched))}"
            )
