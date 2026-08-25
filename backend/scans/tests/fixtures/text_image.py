import io

import pymupdf
from PIL import Image


def render_text_image(lines, width=500, height=250, dpi=200, fontsize=20):
    document = pymupdf.open()
    page = document.new_page(width=width, height=height)
    y = 40
    for line in lines:
        page.insert_text((20, y), line, fontsize=fontsize)
        y += fontsize + 15
    pixmap = page.get_pixmap(dpi=dpi)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    document.close()
    return image


def render_text_image_bytes(lines, **kwargs):
    image = render_text_image(lines, **kwargs)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
