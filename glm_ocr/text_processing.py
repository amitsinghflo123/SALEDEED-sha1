"""Detect generation loops and tidy GLM-OCR text into a readable transcript.

GLM-OCR already writes side-by-side forms as "label : value" rows, so unlike
paddle_ocr there is no label re-pairing: the text is kept as recognised and
only spacing is tidied."""
import re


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


NUMBER = re.compile(r"\d[\d/,.\-]*\d")


def numbers(text):
    """Numbers with at least 2 digits, without separators: '26/7/1' -> '2671'."""
    return {re.sub(r"\D", "", n) for n in NUMBER.findall(text)}


ANY_NUMBER = re.compile(r"\d[\d/,.\-]*\d|\d")
DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}")
MONEY = ("rs", "inr", "rupees", "₹")


def digits(number):
    return re.sub(r"\D", "", number)


def shape(word):
    """'26/7/4min,' -> '#min': two readings of one word match whatever the number is."""
    return re.sub(r"[^\w#₹]", "", ANY_NUMBER.sub("#", word)).lower()


def find_place(shapes, line, i):
    """Index in the first reading of word i of a second-reading line, or None.

    The words around it must be the same and occur only once on the page."""
    for size in (3, 2):
        before, after = line[max(0, i - size):i], line[i + 1:i + 1 + size]
        if sum(s not in ("", "#") for s in before + after) < 2:
            return None  # too little text around the number to be sure
        hits = [j for j in range(len(before), len(shapes) - len(after))
                if shapes[j - len(before):j + 1 + len(after)] == before + [line[i]] + after]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


def use_second_numbers(first, second, land_words):
    """Put the second reading's land numbers in place of the first reading's.

    Returns (text, notes). The page text holds each number once: a number is
    replaced only where its place on the page is certain, the old number is
    nowhere in the second reading and the new one did not lose a part
    ("26/7/4" -> "26/7"). Every difference is described in notes."""
    known, seen_again = numbers(first), {digits(n) for n in ANY_NUMBER.findall(second)}
    text, notes = first, []
    for line in second.splitlines():
        if not re.search(land_words, line, re.I):
            continue  # dates, addresses and amounts read again only add noise
        words = line.split()
        shapes = [shape(w) for w in words]
        for i, word in enumerate(words):
            new = [n for n in NUMBER.findall(word) if digits(n) not in known]
            if not new:
                continue
            around = " ".join(words[max(0, i - 3):i + 4])
            spans = list(re.finditer(r"\S+", text))
            j = find_place([shape(m[0]) for m in spans], shapes, i)
            old = ANY_NUMBER.findall(spans[j][0]) if j is not None else []
            sure = (len(old) == len(ANY_NUMBER.findall(word)) == 1 and digits(old[0]) not in seen_again
                    and len(re.findall(r"\d+", new[0])) >= len(re.findall(r"\d+", old[0]))
                    and re.search(land_words, around, re.I) and not DATE.fullmatch(new[0])
                    and not (i and shapes[i - 1] in MONEY) and shapes[i] != "₹#")
            if sure:
                start = spans[j].start() + spans[j][0].index(old[0])
                text = text[:start] + new[0] + text[start + len(old[0]):]
                notes.append(f'{old[0]} changed to {new[0]} (zoomed reading: "{around}")')
            else:
                notes.append(f'zoomed reading has {", ".join(new)}, page text not changed ("{around}")')
    return text, notes


def tidy(text):
    """Strip line-end spaces and keep at most one blank line between blocks."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def document(pages, numbers=None):
    """Join pages with a visible heading and a form feed between them."""
    numbers = numbers or range(1, len(pages) + 1)
    sections = [f"--- Page {n} ---\n\n{tidy(p) or '[No text recognized]'}"
                for n, p in zip(numbers, pages)]
    return "\n\n\f\n".join(sections) + "\n"
