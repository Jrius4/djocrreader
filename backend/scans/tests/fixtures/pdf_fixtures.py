import pymupdf


def build_pdf_bytes(pages_of_lines, page_size=(400, 200)):
    """Build in-memory PDF bytes; each element of `pages_of_lines` is a list
    of text lines rendered onto its own page."""
    document = pymupdf.open()
    for lines in pages_of_lines:
        page = document.new_page(width=page_size[0], height=page_size[1])
        y = 40
        for line in lines:
            page.insert_text((20, y), line, fontsize=18)
            y += 30
    pdf_bytes = document.tobytes()
    document.close()
    return pdf_bytes


def build_encrypted_pdf_bytes():
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    page.insert_text((20, 40), "secret")
    pdf_bytes = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user"
    )
    document.close()
    return pdf_bytes
