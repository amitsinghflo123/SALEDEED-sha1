"""Paths, rendering settings and local Ollama parameters.   
	Model name, DPI, temperature, tokens, paths, timeout"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF = ROOT / "input" / "SALE DEED.pdf"
OUTPUT_DIR = ROOT / "output"
DPI_CHOICES = (120, 144, 180, 240)
DEFAULT_DPI = 240

MODEL = "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF"
HOST = "127.0.0.1"
PORT = 11434
TIMEOUT = 900
KEEP_ALIVE = "10m"
TEMPERATURE = 0
CONTEXT_SIZE = 8192
PAGE_TOKENS = 4096
HALF_TOKENS = 3072
