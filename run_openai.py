"""Run two passes: an independent review of all pages, then per-deed extraction."""
from openai import APIError

from deed_processing.client import open_client, request_structured
from deed_processing.pages import entries, fresh_folder, read_pages, save
from deed_processing.prompts import EXTRACT_PROMPT, REVIEW_PROMPT
from deed_processing.reports import write_report
from deed_processing.schemas import DeedResult, Review, empty_deed
from deed_processing.validation import check_review, deed_ranges


def review_document(folder, pages, call):
    """Pass B: the model sees every page at once and proposes each deed's start."""
    payload = dict(pages=entries(pages, pages), empty_field_template=empty_deed())
    review = call("independent_review", REVIEW_PROMPT, payload, Review)
    save(folder/"independent_candidates.json", [d.fields.model_dump() for d in review.deeds])
    return review.model_dump()


def finish(folder, source_name, model, pages, review, extract):
    """Pass C: use the model's proposed starts and extract one isolated range per request."""
    numbers = list(pages)
    report = check_review(review, numbers)
    save(folder/"review_checks.json", report)
    if not report["passed"]:
        print(f"Model split needs attention: {report}", flush=True)
    ranges, unassigned = deed_ranges(review, numbers)
    results = [extract(f"deed_{i:02}", nums).model_dump() for i, nums in enumerate(ranges, 1)]
    return write_report(folder, source_name, model, pages, ranges, unassigned, results)


def run_fresh(source, base):
    pages = read_pages(source)
    model, client = open_client()
    with client:
        folder = fresh_folder(base)
        print(f"Starting {model} on {len(pages)} pages. Output: {folder}", flush=True)

        def call(name, instructions, payload, schema):
            print(f"Requesting {name}", flush=True)
            try:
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

        def extract(name, numbers):
            payload = dict(deed_pages=entries(pages, numbers), empty_field_template=empty_deed())
            return call(name, EXTRACT_PROMPT, payload, DeedResult)

        review = review_document(folder, pages, call)
        finish(folder, source.name, model, pages, review, extract)
    return folder
