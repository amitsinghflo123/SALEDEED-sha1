"""Validate local evidence and rebuild the ledger from ordered model decisions."""
import re
import unicodedata
from datetime import date
from decimal import Decimal

from .schemas import ARRAYS, NUMBERS, Deed, empty_deed


def clean(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def supported(claim, text):
    """Require a source quote and a mechanically traceable value within it."""
    quote, value = clean(claim.quote), claim.value
    if not quote or quote not in clean(text):
        return False
    if claim.field in NUMBERS:
        if isinstance(value, str) or value < 0:
            return False
        amounts = re.findall(r"(?<![\d.])\d+(?:,\d+)*(?:\.\d+)?(?!\d)", quote)
        return any(Decimal(n.replace(",", "")) == Decimal(str(value)) for n in amounts)
    if not isinstance(value, str) or not clean(value):
        return False
    if claim.field == "sale_deed_date":
        try:
            dt = date.fromisoformat(value)
        except ValueError:
            return False
        if value != dt.isoformat():
            return False
        dates = re.findall(r"(?<!\d)(\d{1,4})[-./ ](\d{1,2})[-./ ](\d{1,4})(?!\d)", quote)
        return any(tuple(map(int, parts)) in ((dt.day, dt.month, dt.year),
                                              (dt.year, dt.month, dt.day)) for parts in dates)
    return clean(value) in quote


def combine(records):
    """Retain conflicting scalar evidence separately and leave its output null."""
    values = {}
    for record in records:
        claim = record["claim"]
        items = values.setdefault(claim.field, {})
        items.setdefault(claim.value, []).append(record["page"])
    data, conflicts = empty_deed(), {}
    for key, items in values.items():
        if key in ARRAYS:
            data[key] = list(items)
        elif len(items) > 1:
            conflicts[key] = sorted({page for pages in items.values() for page in pages})
        else:
            parts = key.split(".")
            target = data if len(parts) == 1 else data[parts[0]]
            target[parts[-1]] = next(iter(items))
    return Deed.model_validate(data).model_dump(), conflicts


def decision_evidence(quote, text):
    """A partial quote is a review signal, never a verified field value."""
    quote, text = clean(quote), clean(text)
    if quote in text and (quote or not text):
        return "exact"
    # Require an uninterrupted, substantial excerpt on this particular page.
    # Bound comparison work even for long, repetitive OCR responses.
    for part in re.split(r"\.{3,}|…", quote):
        words = part.split()
        for i in range(min(128, len(words)-7)):
            excerpt = " ".join(words[i:i+8])
            if len(excerpt) >= 40 and excerpt in text:
                return "partial"
    return "missing"


def rebuild(decisions, pages):
    """Replay from scratch so a verified boundary can move without stale fields."""
    groups, held, issues = [], [], {}
    active = None
    previous = 0
    for item in decisions:
        n = item.page
        text = pages[n]
        warnings = list(item.review)
        if n != previous + 1:
            active = None
            warnings.append("Missing input before this page")
        previous = n
        unreliable = "[unreliable ocr" in text.lower() or "[no text recognized]" in text.lower()
        if unreliable or not text.strip():
            warnings.append("Check scan quality")
        quote = clean(item.quote)
        match = decision_evidence(quote, text)
        relationship = item.relationship
        if match == "partial":
            warnings.append("Partial decision quote. Check boundary against source.")
        if match == "missing" or not item.reason.strip():
            warnings.append("Missing or unsupported decision evidence")
            active = None
        elif relationship == "NEW_DEED":
            if unreliable or not text.strip() or not quote:
                active = None
                warnings.append("Cannot establish start from poor OCR alone")
            else:
                active = dict(deed_id=f"deed_{len(groups)+1:02d}", pages=[], evidence=[],
                              provisional=match == "partial")
                groups.append(active)
        elif relationship in ("UNCERTAIN", "UNASSIGNED"):
            active = None
            if item.claims:
                warnings.append("Claims on an unassigned or uncertain page were withheld")

        if active is None:
            held.append(n)
            if relationship != "UNASSIGNED":
                warnings.append("Unresolved transaction")
        else:
            if match == "partial":
                active["provisional"] = True
            active["pages"].append(n)
            for claim in item.claims:
                if unreliable or not supported(claim, text):
                    warnings.append(f"Unverified field {claim.field}")
                else:
                    active["evidence"].append(dict(page=n, claim=claim))
        if warnings:
            issues[n] = warnings

    for group in groups:
        group["fields"], conflicts = combine(group["evidence"])
        for field in ("seller_name", "buyer_name"):
            if len(group["fields"][field]) > 1:
                issues.setdefault(group["pages"][0], []).append(
                    f"Check multiple {field} values for spelling variants or distinct parties")
        for field, numbers in conflicts.items():
            for n in numbers:
                issues.setdefault(n, []).append(f"Conflicting {field} on pages {numbers}")
        group["requires_review"] = any(n in issues for n in group["pages"])
    assigned = [n for group in groups for n in group["pages"]]
    if sorted(assigned + held) != [d.page for d in decisions] or len(set(assigned + held)) != len(decisions):
        raise ValueError("Incomplete or overlapping page coverage")
    return groups, held, issues


def context(decisions, pages):
    groups, held, issues = rebuild(decisions, pages)
    active = groups[-1] if groups and groups[-1]["pages"][-1] == decisions[-1].page else None
    return {
        "deed_id": active["deed_id"] if active else None,
        "start_page": active["pages"][0] if active else None,
        "provisional": active["provisional"] if active else False,
        "fields": active["fields"] if active else empty_deed(),
        "recent_held_pages": held[-10:],
        "review_pages": sorted(issues)[-10:],
        "recent_relationships": [{"page": d.page, "relationship": d.relationship,
                                  "reason": d.reason} for d in decisions[-3:]],
    }
