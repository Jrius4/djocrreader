"""Builders shared by the test modules: uploads, scans, and field dicts."""
from django.core.files.uploadedfile import SimpleUploadedFile

from scans.models import Scan
from scans.ocr.parsers.base import make_field

from .text_image import render_text_image_bytes

SCANS_URL = "/api/scans/"


def upload(name, content=b"x", content_type="image/jpeg"):
    """An upload with dummy content — enough to exercise validation."""
    return SimpleUploadedFile(name, content, content_type=content_type)


def image_upload(lines, name="front.png"):
    """A real PNG carrying `lines` as readable text. Needs tesseract to OCR."""
    return SimpleUploadedFile(
        name, render_text_image_bytes(lines), content_type="image/png"
    )


def make_scan(**kwargs):
    return Scan.objects.create(
        file="scans/x.jpg", document_type="national_id", **kwargs
    )


def field(value, confidence=0.9, matched_by="keyword"):
    return make_field(value, confidence, matched_by)
