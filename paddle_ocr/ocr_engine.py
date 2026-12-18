"""Stream OCR from the local Ollama server."""
import base64
import io
import json
from http.client import HTTPConnection

from PIL import Image

from . import config
from .prompts import OCR_PROMPT
from .text_processing import counting, loop_start


def warm_up():
    recognize(Image.new("RGB", (64, 64), "white"), 8)


def recognize(image, limit=config.PAGE_TOKENS):
    """Return (text, stop). stop is 'stop', 'repeat', 'length' or 'error'."""
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=1)
    body = {"model": config.MODEL, "stream": True, "keep_alive": config.KEEP_ALIVE,
            "messages": [{"role": "user", "content": OCR_PROMPT,
                          "images": [base64.b64encode(buffer.getvalue()).decode("ascii")]}],
            "options": {"temperature": config.TEMPERATURE,
                        "num_ctx": config.CONTEXT_SIZE, "num_predict": limit}}
    client = HTTPConnection(config.HOST, config.PORT, timeout=config.TIMEOUT)
    text, stop = "", "error"
    try:
        client.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status == 404:
            raise SystemExit(f"Install the model once with: ollama pull {config.MODEL}")
        for line in response:
            if not line.strip():
                continue
            event = json.loads(line)
            if "error" in event:
                # Ollama aborts runaway output itself. Keep what came before.
                stop = "repeat" if "repeat" in event["error"] else "error"
                break
            text += event.get("message", {}).get("content", "")
            if loop_start(text) is not None or counting(text):
                stop = "repeat"
                break
            if event.get("done"):
                stop = "length" if event.get("done_reason") == "length" else "stop"
                break
    except ConnectionRefusedError:
        raise SystemExit("Start Ollama on this PC and rerun the command.")
    finally:
        client.close()
    if stop != "stop":
        cut = loop_start(text, min_span=60, min_count=3)
        if cut is not None:
            text = text[:cut]
        if counting(text):
            text = ""  # A numbered loop carries no page content.
    return text.strip(), stop
