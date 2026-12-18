"""Shared OCR page loading, batch windows and output files."""
import json
import re
from itertools import count


BATCH_SIZE = 10
OVERLAP = 3


def read_pages(source):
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


def batches(numbers):
    for i in range(0, len(numbers), BATCH_SIZE):
        yield numbers[max(0, i-OVERLAP):i], numbers[i:i+BATCH_SIZE]


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def fresh_folder(base):
    for i in count(1):
        folder = base if i == 1 else base.with_name(f"{base.name}.{i}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            continue



def entries(pages, numbers):
    return [dict(page=n, ocr=pages[n]) for n in numbers]
