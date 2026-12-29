"""Prepare alternative readings for difficult scans."""
from PIL import Image, ImageOps


def enhance(image):
    """Stretch contrast so faint scans and light photocopies read as dark text."""
    return ImageOps.autocontrast(image.convert("L"), cutoff=(2, 1)).convert("RGB")


def halves(image):
    """Split at the lightest row near the middle so printed lines stay whole."""
    gray = enhance(image).convert("L")
    small = gray.resize((1, gray.height), Image.Resampling.BOX)
    ink = [255 - v for v in small.tobytes()]
    h = gray.height
    cut = min(range(h // 3, 2 * h // 3),
              key=lambda y: sum(ink[max(0, y - 4):y + 5]) + abs(y - h / 2) / h)
    return [gray.crop((0, a, gray.width, b)).convert("RGB")
            for a, b in [(0, cut), (cut, h)]]
