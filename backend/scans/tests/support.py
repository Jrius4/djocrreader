"""Shared test helpers."""
import shutil
import tempfile

from django.test import override_settings


class IsolatedMediaMixin:
    """Point MEDIA_ROOT at a throwaway directory for the whole test class.

    Django does not isolate MEDIA_ROOT during tests, so any test that posts a
    file writes it into the real media directory and leaves it there. That
    quietly buries the document corpus under test artifacts and grows without
    bound — one run of the upload tests used to leak five files.
    """

    @classmethod
    def setUpClass(cls):
        cls._media_dir = tempfile.mkdtemp(prefix="scans-test-media-")
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_dir)
        cls._media_override.enable()
        # Cleanups run last-in-first-out: disable the override, then delete.
        cls.addClassCleanup(shutil.rmtree, cls._media_dir, ignore_errors=True)
        cls.addClassCleanup(cls._media_override.disable)
        super().setUpClass()
