"""Read the model, reasoning effort and rolling batch settings from the environment.

Load the project .env before tracing starts. Existing environment values take
precedence, including the offline test suite's tracing and batch settings.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_FILE)


def model_name():
    """Select the model for a new client."""
    return os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"


EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def reasoning_effort():
    """OPENAI_REASONING_EFFORT from .env, e.g. low; None = the model's default.
    Only reasoning models (GPT-5 and GPT-6) accept it: leave it empty for gpt-4.1."""
    effort = (os.getenv("OPENAI_REASONING_EFFORT") or "").strip().lower()
    if effort and effort not in EFFORTS:
        raise SystemExit(f"OPENAI_REASONING_EFFORT must be one of {', '.join(EFFORTS)}, not {effort!r}.")
    return effort or None


def model_label(model):
    effort = reasoning_effort()
    return f"{model} (reasoning {effort})" if effort else model


BATCH_SIZE = 20  # new pages per request (OPENAI_BATCH_SIZE in .env overrides)
OVERLAP = 3      # last pages of the previous batch, sent again for context (OPENAI_OVERLAP)


def batch_settings():
    """Pages per request and overlap pages, from .env or the defaults above."""
    try:
        size = int(os.getenv("OPENAI_BATCH_SIZE") or BATCH_SIZE)
        overlap = int(os.getenv("OPENAI_OVERLAP") or OVERLAP)
    except ValueError:
        raise SystemExit("OPENAI_BATCH_SIZE and OPENAI_OVERLAP must be whole numbers.") from None
    if not 5 <= size <= 40 or not 1 <= overlap < size:
        raise SystemExit("Use OPENAI_BATCH_SIZE from 5 to 40 and OPENAI_OVERLAP from 1 to "
                         "one less than the batch size.")
    return size, overlap
