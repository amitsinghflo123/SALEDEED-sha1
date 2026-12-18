"""Validate page choices and render one PDF page at a time.
	PDF loading, page selection, image conversion """
import pymupdf
from PIL import Image


def selection(spec, total):
    if not total:
        raise SystemExit("The PDF has no pages.")
    if not spec:
        return list(range(1, total + 1))
    pages = []
    for part in spec.split(","):
        start, _, end = part.partition("-")
        if not start.isdecimal() or (end and not end.isdecimal()):
            raise SystemExit("Use page numbers or ranges, e.g. 1-3,7.")
        first, last = int(start), int(end or start)
        if not 1 <= first <= last <= total:
            raise SystemExit(f"Choose ascending ranges between 1 and {total}")
        pages.extend(range(first, last + 1))
    return pages


def iter_pages(path, spec, dpi):
    with pymupdf.open(path) as pdf:
        for n in selection(spec, len(pdf)):
            pix = pdf[n - 1].get_pixmap(dpi=dpi, alpha=False)
            yield n, Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
