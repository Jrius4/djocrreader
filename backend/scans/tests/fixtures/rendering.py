"""Drawing text onto a PyMuPDF page — the basis of both the PDF and the
image fixtures, which only differ in what they do with the rendered page.
"""


def add_text_page(document, lines, size=(400, 200), fontsize=18, line_gap=30):
    """Append a page carrying `lines` as left-aligned text, and return it."""
    page = document.new_page(width=size[0], height=size[1])
    y = 40
    for line in lines:
        page.insert_text((20, y), line, fontsize=fontsize)
        y += line_gap
    return page
