"""Filename rules shared by upload validation and the OCR pipeline.

The extension is the only thing that decides both whether an upload is
accepted and whether it is rendered as a PDF, so both callers must read it
the same way.
"""
import os


def file_extension(name):
    """Lowercase extension of `name` without the dot; "" when there is none."""
    return os.path.splitext(name)[1].lstrip(".").lower()


def is_pdf(name):
    return file_extension(name) == "pdf"
