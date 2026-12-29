"""OCR page loading, batch windows and output files."""
import json
import re
from itertools import count


def read_pages(source):
    """Load numbered UTF-8 files in numeric order, preserving original page IDs."""
    pages = {}
    for path in source.iterdir():
        match = re.fullmatch(r"page_(\d+)\.txt", path.name, re.I)
        if match and path.is_file():
            n = int(match[1])
            if n < 1 or n in pages:
                raise ValueError(f"Invalid or duplicate page number {n}")
            pages[n] = path.read_bytes().decode("utf-8")
    if not pages:
        raise ValueError("No page_NNN.txt files in the input directory")
    return dict(sorted(pages.items()))


def windows(numbers, size, overlap):
    """Yield (overlap pages from the previous batch, new target pages)."""
    for i in range(0, len(numbers), size):
        yield numbers[max(0, i-overlap):i], numbers[i:i+size]


def save(path, data):
    """Write JSON via a temporary file so readers see complete results."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def fresh_folder(base):
    """Create a unique run directory without overwriting prior results."""
    for i in count(1):
        folder = base if i == 1 else base.with_name(f"{base.name}.{i}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue


def entries(pages, numbers):
    """Pair each requested page number with its OCR text."""
    return [dict(page=n, ocr=pages[n]) for n in numbers]
