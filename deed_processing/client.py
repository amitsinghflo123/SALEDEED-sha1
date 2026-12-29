"""Authenticate and send structured OpenAI requests with optional LangSmith tracing."""
import json
import os
import warnings

from dotenv import load_dotenv

from .config import ENV_FILE, model_name, reasoning_effort

# LangSmith copies each parsed response into the trace; pydantic then warns
# that the typed answer is not one of OpenAI's built-in output types. Harmless.
warnings.filterwarnings("ignore", message="Pydantic serializer warnings", category=UserWarning)

from langsmith.wrappers import wrap_openai  # noqa: E402
from openai import OpenAI  # noqa: E402


def open_client():
    """Load the key from .env; no automatic retries."""
    load_dotenv(ENV_FILE)
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY in the environment or private .env file.")
    model = model_name()
    client = wrap_openai(OpenAI(base_url="https://api.openai.com/v1", max_retries=0, timeout=120))

    return model, client


def request_structured(client, model, instructions, payload, schema):
    """Return a complete parsed answer or raise before saving the batch."""
    effort = reasoning_effort()
    response = client.responses.parse(
        model=model, instructions=instructions, store=False,
        input=json.dumps(payload, ensure_ascii=False), text_format=schema,
        **({"reasoning": {"effort": effort}} if effort else {}),
    )
    if response.status != "completed" or response.output_parsed is None:
        raise ValueError("No complete structured response. Batch was not committed.")
    return response.output_parsed
