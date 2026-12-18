"""Check proposed ranges and evidence without making semantic decisions."""
import re
from datetime import date
from decimal import Decimal

from .schemas import NUMBERS
from .transactions import clean


def check_review(review, numbers):
    """Report structural problems in the model's answer. Never change it."""
    seen, overlaps, problems = {}, set(), []
    for i, deed in enumerate(review["deeds"], 1):
        start, end = deed["start_page"], deed["end_page"]
        if start > end:
            problems.append(f"deed {i}: start page {start} after end page {end}")
        for n in range(start, end + 1):
            if n in seen:
                overlaps.add(n)
            seen[n] = i
    for n in review["unresolved_pages"]:
        if n in seen:
            overlaps.add(n)
        seen.setdefault(n, 0)
    missing = [n for n in numbers if n not in seen]
    unknown = sorted(set(seen) - set(numbers))
    ids = {}
    for i, deed in enumerate(review["deeds"], 1):
        for value in deed["identifiers"]:
            ids.setdefault(compact(value), []).append(i)
    shared = {k: v for k, v in ids.items() if len(set(v)) > 1}
    if not review["deeds"]:
        problems.append("no deeds returned")
    problems += [f"deed {i} has no identifiers" for i, d in enumerate(review["deeds"], 1)
                 if not d["identifiers"]]
    return dict(passed=not (missing or overlaps or unknown or shared or problems),
                pages_missing=missing, pages_overlapping=sorted(overlaps),
                pages_unknown=unknown, identifiers_shared_by_deeds=shared, problems=problems)


def compact(text):
    return "".join(text.split()).upper()


def deed_ranges(review, numbers):
    """Keep the model's start pages. Each deed ends before the next start,
    the rule the prompt gives, so trailing blank pages stay with their deed."""
    starts = sorted({d["start_page"] for d in review["deeds"] if d["start_page"] in numbers})
    ranges = []
    for i, start in enumerate(starts):
        stop = starts[i + 1] if i + 1 < len(starts) else None
        ranges.append([n for n in numbers if n >= start and (stop is None or n < stop)])
    unassigned = [n for n in numbers if not starts or n < starts[0]]
    return ranges, unassigned


def verify_identifiers(results, ranges, pages):
    """An identifier counts only if its quote is on the stated page, that page
    belongs to this deed, the value is inside the quote, and no other deed
    claims the same number."""
    checked, owners = [], {}
    for i, (result, numbers) in enumerate(zip(results, ranges)):
        items = []
        for ident in result["identifiers"]:
            quote = clean(ident["quote"])
            if ident["page"] not in numbers:
                problem = f"page {ident['page']} is outside this deed"
            elif not quote or quote not in clean(pages[ident["page"]]):
                problem = f"quote not found on page {ident['page']}"
            elif not re.search(r"\d", ident["value"]) or compact(ident["value"]) not in compact(quote):
                problem = "value is not inside its quote"
            else:
                problem = None
                owners.setdefault((ident["kind"], compact(ident["value"])), set()).add(i)
            items.append(dict(ident, verified=problem is None, problem=problem))
        checked.append(items)
    for items in checked:
        for item in items:
            deeds = owners.get((item["kind"], compact(item["value"])), set())
            if item["verified"] and len(deeds) > 1:
                item.update(verified=False,
                            problem=f"same number verified in deeds {[d + 1 for d in sorted(deeds)]}")
    return checked


NUMBER = re.compile(r"(?<![\d.])\d+(?:,\d+)*(?:\.\d+)?(?!\d)")
DATE = re.compile(r"(?<!\d)(\d{1,4})[-./ ](\d{1,2})[-./ ](\d{1,4})(?!\d)")


def check_fields(fields, text):
    """Report-only: list numbers, khasra numbers and the date that do not
    appear anywhere in this deed's own pages."""
    found = {Decimal(n.replace(",", "")) for n in NUMBER.findall(text)}
    flat = clean(text).lower()
    missing = []
    for key in sorted(NUMBERS):
        head, _, tail = key.partition(".")
        value = fields[head][tail] if tail else fields[head]
        if value is not None and Decimal(str(value)) not in found:
            missing.append(key)
    missing += [f"khasra_number {k}" for k in fields["khasra_number"] if clean(k).lower() not in flat]
    if fields["sale_deed_date"]:
        day = date.fromisoformat(fields["sale_deed_date"])
        forms = ((day.day, day.month, day.year), (day.year, day.month, day.day))
        if not any(tuple(map(int, parts)) in forms for parts in DATE.findall(text)):
            missing.append("sale_deed_date")
    return missing
