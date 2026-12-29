"""Paths, rendering settings and local Ollama parameters for GLM-OCR.
	Model name, DPI, temperature, tokens, paths, timeout, model reloads"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF = ROOT / "input" / "SALE DEED.pdf"
OUTPUT_DIR = ROOT / "output" / "glm_ocr"  # PaddleOCR results in output/ are never touched
DPI_CHOICES = (120, 144, 180, 240)
DEFAULT_DPI = 240

MODEL = "glm-ocr:q8_0"  # 0.9B, 1.8 GB: fits fully on a 4 GB GPU (the F16 tag is 2.7 GB)
HOST = "127.0.0.1"
PORT = 11434
TIMEOUT = 900
KEEP_ALIVE = "10m"
TEMPERATURE = 0
CONTEXT_SIZE = 8192
PAGE_TOKENS = 4096
HALF_TOKENS = 3072

# Ollama's GLM-OCR runner keeps about 0.15 GB more memory after every image.
# On an 8 GB PC it ran out after 8 pages, so the model is reloaded regularly
# (about 1 s) and once more after an error.
RELOAD_EVERY = 6  # model readings, not pages: a retried page counts more than once

# Second, zoomed reading. A whole page is shrunk before the model sees it, so
# small digits under a signature can be misread (SALE DEED page 3: khasra
# "26/7/1" read as "26/7/4"; read in two halves it came out right). Pages that
# mention land numbers are read again in two halves. A land number that differs
# replaces the first one in the page text, so the text holds it once; the old
# number goes to review.txt only. About 40% more time.
SECOND_READ = True
SECOND_READ_WORDS = (r"khasra|khatauni|khata|khewat|survey|gata|plot|bigha|biswa|"
                     r"marla|kanal|acre|hectare|sq\.? ?(?:m|mtr|yd|ft)|circle rate|"
                     r"minimum value|market value|खसरा|खाता|बीघा|बिस्वा|सर्किल")
