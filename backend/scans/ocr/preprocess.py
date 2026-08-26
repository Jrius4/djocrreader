import cv2
import numpy as np
from PIL import Image, ImageOps


class ImageLoadError(ValueError):
    """Raised when an uploaded image cannot be decoded."""


def load_and_normalize(file_obj):
    """Load an uploaded image file, fix EXIF rotation, and force RGB.

    Phone-camera photos frequently carry an EXIF orientation tag that OCR
    engines don't read, so this must happen before the image is preprocessed.
    """
    try:
        with Image.open(file_obj) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode != "RGB":
                image = image.convert("RGB")
            return image
    except (OSError, Image.DecompressionBombError) as exc:
        raise ImageLoadError("Uploaded file is not a readable image.") from exc


def _deskew(gray):
    """Estimate and correct small rotation using the text pixel mass."""
    inverted = cv2.bitwise_not(gray)
    _, binary = cv2.threshold(inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    coordinates = cv2.findNonZero(binary)
    if coordinates is None:
        return gray

    # OpenCV >= 4.5 returns the angle in (0, 90]; older builds used [-90, 0).
    # Normalize either convention into a small correction in (-45, 45], so an
    # already-straight page reports ~0 instead of a full 90-degree rotation.
    angle = cv2.minAreaRect(coordinates)[-1]
    if angle > 45:
        angle -= 90
    elif angle < -45:
        angle += 90

    if abs(angle) < 0.1:
        return gray

    height, width = gray.shape
    center = (width // 2, height // 2)
    rotation_matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        gray,
        rotation_matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def preprocess_for_ocr(pil_image):
    """Convert a PIL image into a deskewed, binarized array ready for OCR."""
    rgb_array = np.array(pil_image.convert("RGB"))
    bgr_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr_array, cv2.COLOR_BGR2GRAY)
    deskewed = _deskew(gray)
    return cv2.adaptiveThreshold(
        deskewed,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        15,
    )
