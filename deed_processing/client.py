"""OpenAI transport. No automatic retries or remote conversation state."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from .prompts import INSTRUCTIONS
from .schemas import Batch


def open_client():
    """Use the same environment and request limits for both OpenAI workflows."""
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY in the environment or private .env file.")
    model = os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"
    client = OpenAI(base_url="https://api.openai.com/v1", max_retries=0, timeout=120)

    return model, client


def request_structured(client, model, instructions, payload, schema):
    response = client.responses.parse(
        model=model, instructions=instructions, store=False,
        input=json.dumps(payload, ensure_ascii=False), text_format=schema,
    )
    if response.status != "completed" or response.output_parsed is None:
        raise ValueError("No complete structured response. Batch was not committed.")
    return response.output_parsed


def make_client():
    """Joint pipeline adapter."""
    model, client = open_client()

    def request(payload):
        return request_structured(client, model, INSTRUCTIONS, payload, Batch)

    return model, request
