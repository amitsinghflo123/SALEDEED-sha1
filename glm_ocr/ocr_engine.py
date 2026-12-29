"""Stream GLM-OCR from the local Ollama server, reloading the model regularly."""
import base64
import io
import json
import time
from http.client import HTTPConnection

from PIL import Image

from . import config
from .prompts import DEFAULT_TASK, TASKS
from .text_processing import counting, loop_start

prompt = TASKS[DEFAULT_TASK]  # pipeline.run() sets the chosen task
readings = 0


def post(path, body):
    client = HTTPConnection(config.HOST, config.PORT, timeout=config.TIMEOUT)
    try:
        client.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        return client, client.getresponse()
    except ConnectionRefusedError:
        client.close()
        raise SystemExit("Start Ollama on this PC and rerun the command.")


def unload():
    """Free the runner's memory; the next reading loads the model again."""
    client, response = post("/api/generate", {"model": config.MODEL, "keep_alive": 0})
    response.read()
    client.close()
    time.sleep(1)


def warm_up():
    read_once(Image.new("RGB", (64, 64), "white"), 8)


def recognize(image, limit=config.PAGE_TOKENS):
    """Return (text, stop). stop is 'stop', 'repeat', 'length' or 'error'."""
    global readings
    if readings and readings % config.RELOAD_EVERY == 0:
        unload()
    readings += 1
    text, stop = read_once(image, limit)
    if stop == "error":  # usually out of memory: free it and try once more
        unload()
        text, stop = read_once(image, limit)
    return text, stop


def read_once(image, limit):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", compress_level=1)
    body = {"model": config.MODEL, "stream": True, "keep_alive": config.KEEP_ALIVE,
            "messages": [{"role": "user", "content": prompt,
                          "images": [base64.b64encode(buffer.getvalue()).decode("ascii")]}],
            "options": {"temperature": config.TEMPERATURE,
                        "num_ctx": config.CONTEXT_SIZE, "num_predict": limit}}
    del buffer
    client, response = post("/api/chat", body)
    text, stop = "", "error"
    try:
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
    finally:
        client.close()
    if stop != "stop":
        cut = loop_start(text, min_span=60, min_count=3)
        if cut is not None:
            text = text[:cut]
        if counting(text):
            text = ""  # A numbered loop carries no page content.
    return text.strip(), stop
