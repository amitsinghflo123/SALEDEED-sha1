"""Run GLM-OCR, retry difficult pages and save the transcripts and reports.
	Connecting modules, retry logic, timing, saving results """

import csv
import re
from statistics import median
from time import perf_counter

from . import config, ocr_engine
from .image_processing import enhance, halves
from .ocr_engine import recognize, warm_up
from .prompts import DEFAULT_TASK, TASKS
from .pdf_converter import iter_pages
from .text_processing import document, tidy, use_second_numbers


def second_reading(image, text):
    """Read a page with land numbers again in two halves and correct those numbers in the text."""
    if not config.SECOND_READ or not re.search(config.SECOND_READ_WORDS, text, re.I):
        return text, None
    parts = [recognize(part, config.HALF_TOKENS) for part in halves(image)]
    if not all(s == "stop" for _, s in parts):
        return text, None  # an unfinished second reading proves nothing
    text, notes = use_second_numbers(text, "\n".join(t for t, _ in parts), config.SECOND_READ_WORDS)
    return text, "; ".join(notes) + ". Check against scan" if notes else None


def read_page(image):
    text, stop = recognize(image)
    if stop == "stop" and text:
        text, note = second_reading(image, text)
        return text, stop, note
    # Whole-page reading failed. Retry with stronger contrast, then in halves.
    first = stop
    better, stop = recognize(enhance(image))
    if stop == "stop" and better:
        return better, "enhanced", f"Full page {first}. Read with enhanced contrast"
    text = better if len(better) > len(text) else text
    parts = [recognize(part, config.HALF_TOKENS) for part in halves(image)]
    joined = "\n\n".join(t for t, _ in parts if t).strip()
    clean = all(s == "stop" and t for t, s in parts)
    if clean:
        return joined, "split", f"Full page {first}. Read in two halves, check the join"
    # Keep whichever reading has more text. Both are incomplete.
    best = joined if len(joined) > len(text) else text
    if not best:
        return "", "failed", "No usable text. Check the page manually"
    # Faint and seal pages often produce invented text. Mark it in the transcript.
    best = "[UNRELIABLE OCR: model looped on this page. Text below may be invented. Check the scan.]\n" + best
    return best, "partial", f"Full page {first}, halves {[s for _, s in parts]}. Incomplete, check against scan"


def create_page_folder(pdf):
    """Reserve a fresh folder even if a previous run stopped early."""
    folder = config.OUTPUT_DIR / pdf.stem
    run = 1
    while True:
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            run += 1
            folder = config.OUTPUT_DIR / f"{pdf.stem}.{run}"


def save_page(folder, number, text):
    target = folder / f"page_{number:03d}.txt"
    temp = target.with_suffix(".tmp")
    content = tidy(text) or "[No text recognized]"
    temp.write_text(content + "\n", encoding="utf-8")
    temp.replace(target)


def output_path(pdf, dpi, spec):
    out = config.OUTPUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{pdf.name}.{dpi}dpi"
    if spec:
        stem += ".pages-" + spec.replace(",", "_")
    target, run = out / f"{stem}.txt", 1
    while any(target.with_suffix(s).exists() for s in
              (".txt", ".raw.txt", ".review.txt", ".timings.csv")):
        run += 1
        target = out / f"{stem}.{run}.txt"
    return target


def save_results(target, pages, rows, review):
    # Raw model text for checking, plus the structured transcript.
    target.with_suffix(".raw.txt").write_text(
        "\n\f\n".join(pages) + "\n", encoding="utf-8")
    target.write_text(document(pages, [r["page"] for r in rows]), encoding="utf-8")
    with target.with_suffix(".timings.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if review:
        target.with_suffix(".review.txt").write_text("\n".join(review) + "\n", encoding="utf-8")


def run(pdf=config.DEFAULT_PDF, spec=None, dpi=config.DEFAULT_DPI, task=DEFAULT_TASK):
    if not pdf.is_file():
        raise SystemExit(f"PDF not found: {pdf}")
    ocr_engine.prompt = TASKS[task]
    pages, rows, review = [], [], []
    for n, image in iter_pages(pdf, spec, dpi):
        if not rows:
            started = perf_counter()
            warm_up()
            load = perf_counter() - started
            print(f"Model loaded in {load:.1f}s", flush=True)

        started = perf_counter()
        text, result, note = read_page(image)
        seconds = perf_counter() - started
        if not rows:
            folder = create_page_folder(pdf)
            print(f"Saving individual pages in {folder}", flush=True)
        save_page(folder, n, text)
        pages.append(text)
        rows.append(dict(page=n, seconds=round(seconds, 2), characters=len(text), result=result))
        if note:
            review.append(f"Page {n}: {note}")
            # Next to the pages too: kept if the run stops, and shown by the web viewer.
            (folder / "review.txt").write_text("\n".join(review) + "\n", encoding="utf-8")
        print(f"page {n}: {seconds:.1f}s, {len(text)} chars, {result}", flush=True)

    target = output_path(pdf, dpi, spec)
    save_results(target, pages, rows, review)
    times = [r["seconds"] for r in rows]
    print(f"\n{len(rows)} pages | load {load:.1f}s | {sum(times):.1f}s total | "
          f"{median(times):.1f}s median | {len(review)} pages to review\nSaved {target}")
    return target
