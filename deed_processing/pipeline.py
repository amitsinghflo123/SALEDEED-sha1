"""Run sequential OpenAI batches, save checkpoints and write the merged reports.

A resumed run rebuilds its context by replaying saved answers through the
same merger as fresh responses. Only missing batches call the API.
"""
import json

from .config import BATCH_SIZE, OVERLAP, batch_settings, model_label
from langsmith import trace, traceable
from openai import APIError

from .client import open_client, request_structured
from .context import build_payload
from .merger import merge_deeds
from .pages import fresh_folder, read_pages, save, windows
from .prompts import ROLLING_PROMPT
from .reports import write_report
from .schemas import Rolling


def run_batches(pages, call, done=(), size=BATCH_SIZE, overlap_size=OVERLAP):
    """Process each window and return the accumulated deeds with the last decisions.
    done holds answers already saved by an interrupted run: they are reused in
    order, so the state is rebuilt exactly and only later batches are sent."""
    previous = {}
    for i, (overlap, targets) in enumerate(windows(list(pages), size, overlap_size), 1):
        if i <= len(done):
            answer = done[i - 1]
        else:
            payload = build_payload(pages, targets, overlap, previous.get("deeds", []))
            answer = call(f"batch_{i:02}", ROLLING_PROMPT, payload, Rolling).model_dump()
        previous = dict(answer, deeds=merge_deeds(previous.get("deeds", []), answer["deeds"],
                                                  read_before=targets[0] - 1))
    return previous


def load_saved(folder, pages, overlap_size=OVERLAP):
    """Read batch_01, batch_02 ... from an interrupted run, in order, and check
    that each one decided exactly the pages its batch covers in this input.
    The batch size is taken from batch_01, so a run started with another size
    is resumed with its own size. Returns (answers, total batches, size)."""
    first = folder/"batch_01.json"
    if not first.exists():
        raise SystemExit(f"No saved batch_01.json in {folder}. Nothing to resume.")
    size = len(json.loads(first.read_text(encoding="utf-8")).get("page_decisions", [])) or BATCH_SIZE
    plan = list(windows(list(pages), size, min(overlap_size, size - 1)))
    done = []
    for i, (_, targets) in enumerate(plan, 1):
        path = folder/f"batch_{i:02}.json"
        if not path.exists():
            break
        answer = Rolling.model_validate(json.loads(path.read_text(encoding="utf-8"))).model_dump()
        if [d["page"] for d in answer["page_decisions"]] != targets:
            raise SystemExit(f"{path.name} does not match pages {targets[0]}-{targets[-1]} of this "
                             "input folder. Use the same --input-dir as the interrupted run.")
        done.append(answer)
    return done, len(plan), size


@traceable(name="sale_deed_run")
def run_fresh(source, base, resume=None):
    """Start or resume a run and return the directory containing both reports."""
    pages = read_pages(source)
    size, overlap = batch_settings()
    done, total = ((), None)
    if resume:
        done, total, size = load_saved(resume, pages, overlap)
        overlap = min(overlap, size - 1)
    model, client = open_client()
    label = f"{model_label(model)}, {size}-page batches, {overlap} overlap"
    with client:
        folder = resume or fresh_folder(base)
        if resume:
            print(f"Resuming {folder}: batch_01-batch_{len(done):02} reused, "
                  f"{total - len(done)} of {total} batches left. Model {label}.", flush=True)
        else:
            print(f"Starting {label} on {len(pages)} pages. Output: {folder}", flush=True)

        def call(name, instructions, payload, schema):
            print(f"Requesting {name}", flush=True)
            try:
                with trace(name, run_type="chain"):  # one LangSmith step per batch
                    result = request_structured(client, model, instructions, payload, schema)
            except APIError as error:
                cause = type(error.__cause__).__name__ if error.__cause__ else error.code
                raise SystemExit(f"{name}: {type(error).__name__} ({cause}). No retry. "
                                 f"Saved responses remain in {folder}.") from None
            except ValueError as error:
                raise SystemExit(f"{name}: incomplete or invalid response. "
                                 f"Saved responses remain in {folder}.") from error
            save(folder/f"{name}.json", result.model_dump())
            print(f"Saved {name}", flush=True)
            return result

        last = run_batches(pages, call, done, size, overlap)
        write_report(folder, source.name, label, len(pages), last, last_page=max(pages),
                     pages=pages)
    return folder
