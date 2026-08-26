from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from django.test import SimpleTestCase

from scans.ocr.pdf import PdfRenderError, render_pdf_pages

from .fixtures.pdf_fixtures import build_encrypted_pdf_bytes, build_pdf_bytes


class RenderPdfPagesTests(SimpleTestCase):
    def test_renders_single_page_to_one_image(self):
        pdf_bytes = build_pdf_bytes([["HELLO WORLD"]])

        pages = render_pdf_pages(pdf_bytes)

        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].mode, "RGB")

    def test_renders_multi_page_pdf_in_order(self):
        pdf_bytes = build_pdf_bytes([["PAGE ONE"], ["PAGE TWO"], ["PAGE THREE"]])

        pages = render_pdf_pages(pdf_bytes)

        self.assertEqual(len(pages), 3)

    def test_corrupt_pdf_raises_pdf_render_error(self):
        with self.assertRaises(PdfRenderError):
            render_pdf_pages(b"not a pdf at all")

    def test_encrypted_pdf_raises_pdf_render_error(self):
        pdf_bytes = build_encrypted_pdf_bytes()

        with self.assertRaises(PdfRenderError):
            render_pdf_pages(pdf_bytes)

    def test_empty_pdf_raises_pdf_render_error_and_closes_document(self):
        document = Mock(is_encrypted=False, page_count=0)

        with patch("scans.ocr.pdf.pymupdf.open", return_value=document):
            with self.assertRaisesRegex(PdfRenderError, "no pages"):
                render_pdf_pages(b"empty")

        document.close.assert_called_once_with()

    def test_alpha_pixmap_is_converted_to_rgb(self):
        pixmap = SimpleNamespace(
            alpha=1,
            width=1,
            height=1,
            samples=bytes([255, 0, 0, 128]),
        )
        page = Mock()
        page.get_pixmap.return_value = pixmap
        document = MagicMock(is_encrypted=False, page_count=1)
        document.__iter__.return_value = iter([page])

        with patch("scans.ocr.pdf.pymupdf.open", return_value=document):
            pages = render_pdf_pages(b"pdf", dpi=150)

        self.assertEqual(pages[0].mode, "RGB")
        page.get_pixmap.assert_called_once_with(dpi=150)
        document.close.assert_called_once_with()
