"""Detect generation loops and format raw OCR into a readable transcript."""
import re
from difflib import SequenceMatcher
from pathlib import Path


def loop_start(text, min_span=200, min_count=4):
    """Return where a repeating tail begins (keeping one copy), or None."""
    for n in range(1, min(200, len(text) // min_count) + 1):
        unit, count = text[-n:], 1
        while text.endswith(unit * (count + 1)):
            count += 1
        if count >= min_count and count * n >= min_span:
            return len(text) - (count - 1) * n
    return None


def counting(text, lines=20):
    """True when the last lines differ only in their numbers, e.g. 1. 2. 3. ..."""
    tail = [re.sub(r"\d+", "#", l.strip()) for l in text.splitlines() if l.strip()][-lines:]
    if len(tail) == lines and len(set(tail)) == 1:
        return True
    # The same loop on one line: "1. 2. 3. 4. ..."
    words = re.sub(r"\d+", "#", text[-600:]).split()[-40:]
    return len(words) == 40 and len(set(words)) == 1


# Field names printed on Delhi e-stamp certificates and the deed's summary box.
# Only these are re-paired, so prose and other tables are never rearranged.
KNOWN_LABELS = [
    "Certificate No.", "Certificate Issued Date", "Account Reference",
    "Unique Doc. Reference", "Purchased by", "Description of Document",
    "Property Description", "Consideration Price (Rs.)", "First Party",
    "Second Party", "Stamp Duty Paid By", "Stamp Duty Amount(Rs.)",
    "Locality", "Category", "Area of land", "Circle Rate of land",
    "Circle Rate Amount", "Consideration Amount", "Stamp Duty paid",
]


def key(text):
    return re.sub(r"[^a-z]", "", text.lower())


def is_label(line):
    # Bare labels carry no digits and no ": value" part.
    if re.search(r"\d|:\s*\S", line):
        return False
    k = key(line)
    return bool(k) and len(line) <= 45 and any(
        SequenceMatcher(None, k, key(known)).ratio() >= 0.85 for known in KNOWN_LABELS)


def blocks(text):
    groups = []
    for b in re.split(r"\n\s*\n", text.strip()):
        lines = b.splitlines()
        if not b.strip():
            continue
        # The model sometimes breaks one label list into two blocks. Rejoin them.
        if groups and all(map(is_label, lines)) and is_label(groups[-1][-1]):
            groups[-1] += lines
        else:
            groups.append(lines)
    return groups


def value_items(lines):
    """Group value lines. "(Thirty Eight Lakh ... only)" continues the previous value."""
    items = []
    for line in lines:
        line = line.strip()
        if items and (line.startswith("(") or not line):
            items[-1].append(line)
        else:
            items.append([re.sub(r"^:\s*", "", line)])
    return items


def fits(label, value):
    """Cheap check that a value can belong to a label: amounts look like money,
    dates and numbers contain digits. Text labels accept any text."""
    k = key(label)
    if "amount" in k or "price" in k or k == "stampdutypaid":
        amount = re.sub(r"\s*\(.*\)\s*$", "", value.strip())  # drop "(... only)"
        return bool(re.fullmatch(r"(rs\.?\s*)?[\d,]+(\.\d+)?\s*(/-)?", amount, re.I))
    if "date" in k or "rate" in k or k.endswith("no"):
        return bool(re.search(r"\d", value))
    return True


def is_text_label(label):
    k = key(label)
    return not ("amount" in k or "price" in k or "date" in k or "rate" in k
                or k.endswith("no") or k == "stampdutypaid")


def label_run(block):
    """Index range of the first run of 3+ consecutive known labels, or None."""
    i = 0
    while i < len(block):
        j = i
        while j < len(block) and is_label(block[j]):
            j += 1
        if j - i >= 3:
            return i, j
        i = j + 1
    return None


def assign(labels, items):
    """Give each label its value. When there are more value lines than labels,
    a long line of a text label may continue on the next line (a wrapped
    address). Accept only if exactly one assignment fits; otherwise None."""
    extra = len(items) - len(labels)
    if extra < 0 or extra > 2:
        return None
    widest = max(len(item[0]) for item in items)
    found = []

    def walk(li, vi, left, rows):
        if li == len(labels):
            if vi == len(items) and left == 0:
                found.append(list(rows))
            return
        label = labels[li]
        if vi >= len(items) or is_label(items[vi][0]):
            return
        if not fits(label, items[vi][0]):
            return
        value = list(items[vi])
        walk(li + 1, vi + 1, left, rows + [(label, value)])
        # Absorb following lines only for a text label whose line is long
        # enough to have wrapped.
        take = value
        for n in range(1, left + 1):
            if (not is_text_label(label) or vi + n >= len(items)
                    or len(items[vi + n - 1][0]) < 0.8 * widest):
                break
            take = take[:1] and [take[0] + " " + items[vi + n][0]] + take[1:] + items[vi + n][1:]
            walk(li + 1, vi + n + 1, left - n, rows + [(label, take)])

    walk(0, 0, extra, [])
    return found[0] if len(found) == 1 else None


def pair(groups, i):
    """Pair a run of known labels in groups[i] with the values that follow it,
    in the same block or the next blocks.

    Returns (prefix_lines, rows, blocks_used) only when every label gets
    exactly one value (see assign). Otherwise the text stays as the model
    wrote it.
    """
    block = groups[i]
    found = label_run(block)
    if not found:
        return None
    start, end = found
    labels = [l.strip() for l in block[start:end]]
    items = value_items(block[end:]) if end < len(block) else []
    j = i + 1
    while j < len(groups) and len(items) < len(labels):
        items += value_items(groups[j])
        j += 1
    rows = assign(labels, items)
    if rows is None:
        return None
    return block[:start], rows, j - i


def inline_rows(block):
    """Align lines that already hold "Label : value" or "Label ..... value"."""
    rows = []
    for line in block:
        m = re.match(r"^(\S[^:]{1,44}?)\s*:\s+(\S.*)$", line.strip())
        if not m:
            return None
        rows.append((m.group(1), [m.group(2)]))
    return rows if len(rows) >= 3 else None


def render(rows):
    width = max(len(label) for label, _ in rows)
    out = []
    for label, (first, *rest) in rows:
        out.append(f"{label.ljust(width)}  : {first}")
        out.extend(" " * (width + 4) + extra for extra in rest if extra)
    return out


def dotted(line):
    """Stamp Duty.....3%...Rs. 115500.00 -> aligned columns."""
    if len(line) > 80:
        return None
    parts = [p.strip() for p in re.split(r"\.{3,}", line) if p.strip()]
    return parts if len(parts) >= 2 and re.search(r"\d", parts[-1]) else None


def structure(text):
    if text.startswith("[UNRELIABLE OCR"):
        return text.strip()  # Leave invented text untouched and clearly marked.
    groups = blocks(text)
    out = []
    i = 0
    while i < len(groups):
        block = groups[i]
        paired = pair(groups, i)
        if paired:
            prefix, rows, used = paired
            if prefix:
                out.append("\n".join(prefix))
            out.append("\n".join(render(rows)))
            i += used
            continue
        rows = inline_rows(block)
        if rows:
            out.append("\n".join(render(rows)))
        elif all(dotted(l) for l in block):
            cells = [dotted(l) for l in block]
            widths = [max(len(c[j]) for c in cells if len(c) > j) for j in range(max(map(len, cells)))]
            out.append("\n".join("   ".join(v.ljust(widths[j]) for j, v in enumerate(c)).rstrip()
                                 for c in cells))
        else:
            out.append("\n".join(block))
        i += 1
    return "\n\n".join(out)


def document(pages, numbers=None):
    """Join structured pages with a visible heading and a form feed between them."""
    numbers = numbers or range(1, len(pages) + 1)
    sections = [f"--- Page {n} ---\n\n{structure(p) or '[No text recognized]'}"
                for n, p in zip(numbers, pages)]
    return "\n\n\f\n".join(sections) + "\n"


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description="Reformat an existing OCR transcript in place.")
    cli.add_argument("transcript", type=Path, help="Formatted .txt path with a .raw.txt companion")
    source = cli.parse_args().transcript
    if source.suffix != ".txt" or source.name.endswith(".raw.txt"):
        cli.error("Specify the formatted .txt path to preserve the raw transcript.")
    raw = source.with_suffix(".raw.txt")
    if not raw.exists():
        raw.write_bytes(source.read_bytes())
    pages = raw.read_text(encoding="utf-8").split("\n\f\n")
    source.write_text(document(pages), encoding="utf-8")
    print(f"Structured {len(pages)} pages in {source}")
