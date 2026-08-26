import io

import pymupdf
from PIL import Image

from .rendering import add_text_page


def render_text_image(lines, width=500, height=250, dpi=200, fontsize=20):
    document = pymupdf.open()
    page = add_text_page(
        document,
        lines,
        size=(width, height),
        fontsize=fontsize,
        line_gap=fontsize + 15,
    )
    pixmap = page.get_pixmap(dpi=dpi)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    document.close()
    return image


def render_text_image_bytes(lines, **kwargs):
    image = render_text_image(lines, **kwargs)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
