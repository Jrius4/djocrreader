from django.test import SimpleTestCase

from scans.ocr.pdf import MAX_PDF_PAGES, PdfRenderError, render_pdf_pages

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

    def test_rejects_excessive_page_count(self):
        pdf_bytes = build_pdf_bytes([[] for _ in range(MAX_PDF_PAGES + 1)])

        with self.assertRaisesRegex(PdfRenderError, "at most"):
            render_pdf_pages(pdf_bytes)

    def test_rejects_excessive_rendered_dimensions(self):
        pdf_bytes = build_pdf_bytes([[]], page_size=(10_000, 10_000))

        with self.assertRaisesRegex(PdfRenderError, "dimensions are too large"):
            render_pdf_pages(pdf_bytes)
