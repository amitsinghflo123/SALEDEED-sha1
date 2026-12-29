"""OCR with Qwen3-VL 2B (local Ollama), for comparison with PaddleOCR-VL.

Reuses paddle_ocr's PDF rendering, retries, loop detection and formatting.
Only the model, the prompt, the context size and the output folder differ:
results go to output/qwen_ocr/, so PaddleOCR results are never overwritten.

Unlike PaddleOCR-VL, Qwen follows a written prompt, so it is asked to keep
the page layout and write each table row as "label : value".

    python qwen_ocr.py --input "input\\sale deed 58.pdf" --pages 1-3
    python qwen_ocr.py --input "input\\sale deed 58.pdf"
"""
import argparse
import json
import time
from http.client import HTTPConnection
from pathlib import Path

from paddle_ocr import config, ocr_engine, pipeline

MODEL = "qwen3-vl:2b-instruct"
DEFAULT_DPI = 240  # fewer image tokens than 240, to fit a 4 GB GPU
CONTEXT_SIZE = 16384  # a page image alone can take several thousand tokens

PROMPT = """Transcribe ALL text on this scanned page exactly as printed.
Rules:
- Copy every character exactly: names, numbers, dates, amounts, certificate
  and khasra numbers. Do not correct, translate, summarise or add anything.
- Keep the reading order of the page, top to bottom.
- Keep Hindi and other scripts in their original script.
- For a table or a form where labels and values sit side by side, write one
  row per line as "label : value", e.g. "Certificate No. : <value>".
  Keep a value's continuation (e.g. an amount in words) on the next line.
- Keep paragraphs as paragraphs, with a blank line between them.
- If a word cannot be read, write [illegible]. Do not guess.
- Output only the transcription, no comments."""

# Ollama's runner keeps memory after every image. On sale deed 58 it ran out
# ("std::bad_alloc") after page 26 and every later page failed in 1 s with no
# text. So the model is reloaded regularly, and once more after an error.
RELOAD_EVERY = 4  # model readings, not pages: a retried page counts more than once
STOP_AFTER_ERRORS = 3  # readings in a row that fail even after a reload
shared_recognize = ocr_engine.recognize
readings = errors = 0


def unload():
    """Free the runner's memory; the next reading loads the model again."""
    client = HTTPConnection(config.HOST, config.PORT, timeout=60)
    try:
        client.request("POST", "/api/generate", json.dumps({"model": config.MODEL, "keep_alive": 0}),
                       {"Content-Type": "application/json"})
        client.getresponse().read()
    finally:
        client.close()
    time.sleep(1)


def recognize(image, limit=config.PAGE_TOKENS):
    global readings, errors
    if readings and readings % RELOAD_EVERY == 0:
        unload()
    readings += 1
    text, stop = shared_recognize(image, limit)
    if stop == "error":
        unload()
        text, stop = shared_recognize(image, limit)
    errors = errors + 1 if stop == "error" else 0
    if errors >= STOP_AFTER_ERRORS:
        # Better to stop than to save empty pages; finished pages stay saved.
        raise SystemExit("Ollama keeps failing (probably out of memory). Close other programs, "
                         "then run the remaining pages with --pages.")
    return text, stop


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--input", type=Path, default=config.DEFAULT_PDF, help="PDF file")
    cli.add_argument("--pages", help="One-based pages, e.g. 1-10 or 6,18,20 (default: all)")
    cli.add_argument("--dpi", type=int, choices=config.DPI_CHOICES, default=DEFAULT_DPI)
    args = cli.parse_args()

    # Same pipeline, different model, prompt and output folder.
    config.MODEL = MODEL
    config.CONTEXT_SIZE = CONTEXT_SIZE
    config.OUTPUT_DIR = config.OUTPUT_DIR / "qwen_ocr"
    ocr_engine.OCR_PROMPT = PROMPT
    pipeline.recognize = recognize
    pipeline.run(args.input, args.pages, args.dpi)


if __name__ == "__main__":
    main()
