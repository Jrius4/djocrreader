"""Hand-authored fixtures simulating normalized PaddleOCR output.

Each fixture is a list of {"text", "confidence", "bbox"} dicts, already
sorted top-to-bottom, matching what scans.ocr.engine.run_ocr() returns.
"""


def _line(text, confidence, y):
    return {"text": text, "confidence": confidence, "bbox": [[10, y], [200, y], [200, y + 20], [10, y + 20]]}


NATIONAL_ID_LINES = [
    _line("REPUBLIC OF EXAMPLIA", 0.98, 0),
    _line("NATIONAL IDENTITY CARD", 0.97, 25),
    _line("Name:", 0.95, 60),
    _line("JANE MUKASA", 0.96, 85),
    _line("ID No: CM12345678AB9C", 0.90, 120),
    _line("Date of Birth: 12/05/1990", 0.88, 155),
    _line("Sex: F", 0.93, 190),
    _line("Date of Issue: 01/01/2020", 0.85, 225),
    _line("Address:", 0.80, 260),
    _line("Plot 4 Freedom Ave, Example City", 0.82, 285),
]

DRIVERS_LICENSE_LINES = [
    _line("DRIVER'S LICENSE", 0.97, 0),
    _line("Name: JOHN DOE", 0.95, 40),
    _line("License No: DL987654321", 0.91, 75),
    _line("Date of Birth: 03/11/1985", 0.89, 110),
    _line("Expiry: 03/11/2029", 0.87, 145),
    _line("Class: B", 0.92, 180),
]

# Simulates an OCR misread of the "Date of Birth" label.
NOISY_LABEL_LINES = [
    _line("Date cf Birth: 07/07/1999", 0.70, 0),
    _line("Some other text", 0.60, 40),
]
