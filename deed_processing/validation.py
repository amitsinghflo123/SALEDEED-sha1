"""Check OCR evidence, normalize field values and collect conflicts.

Validation can change amounts, survey identifiers and registration numbers
in the merged records. Saved model responses remain untouched.
"""
import re
from collections import Counter

# Items compared by their number: "Rs. 38,50,000/-" = "3,850,000.00 Rupees".
MONEY = {"selling_price", "consideration_amount", "circle_rate_amount", "circle_rate_per_area"}
AREA = {"bigha", "biswa"}


def squash(text):
    """Text as a reader compares it: case, spaces, punctuation, currency words,
    digit separators and .00 do not matter; Bighas/Bishwa are Bigha/Biswa."""
    text = str(text).lower()
    text = re.sub(r"\b(?:rs|inr|rupees?|only)\b\.?|/-|₹", " ", text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"(?<=\d)\.0+(?!\d)", "", text)
    text = re.sub(r"\bbighas?\b", "bigha", text)
    text = re.sub(r"\b(?:biswas?|bishwas?)\b", "biswa", text)
    return re.sub(r"[^0-9a-z/\u0900-\u097f.]", "", text)


# Number words, English and Hindi, with common spellings ("fourty", "lac").
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen").split()
TENS = dict(twenty=20, thirty=30, forty=40, fourty=40, fifty=50, sixty=60, seventy=70, eighty=80,
            ninety=90, ninty=90)
HINDI = ("एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
         "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस "
         "चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस "
         "छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन "
         "उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर "
         "तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी "
         "चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानबे बानबे तिरानबे चौरानबे पंचानबे "
         "छियानबे सत्तानबे अट्ठानबे निन्यानबे").split()
UNITS = {**{w: n for n, w in enumerate(ONES)}, **TENS, **{w: n for n, w in enumerate(HINDI, 1)},
         "पाँच": 5, "छः": 6}
SCALES = {"hundred": 100, "thousand": 1000, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5,
          "crore": 10**7, "crores": 10**7, "million": 10**6, "billion": 10**9,
          "सौ": 100, "हजार": 1000, "हज़ार": 1000, "लाख": 10**5, "करोड़": 10**7, "करोड": 10**7}
FILLER = {"rs", "inr", "rupee", "rupees", "only", "and", "of", "the", "sum", "amount", "a",
          "रुपये", "रुपए", "रु", "मात्र", "केवल", "और"}


def words_to_number(text):
    """'Twenty Two Lakh Forty Five Thousand Eight Hundred Thirty Four Only' ->
    2245834; also '22 lakh 45 thousand' and Hindi words. None when a word is not
    a number word (so nothing is guessed). Paise are ignored."""
    text = text.lower()
    # "... Rupees and Fifty Paise": the paise part is not counted.
    text = re.sub(r"(?:\brupees?\b|\band\b|रुपये|और)\s+[^,;()]*?(?:\bpais[ae]\b|पैसे).*$", "", text)
    text = re.split(r"\bpais[ae]\b|पैसे", text)[0]
    total = current = 0
    seen = False
    for word in re.findall(r"[a-z]+|\d+(?:\.\d+)?|[\u0900-\u097f]+", text.replace("-", " ")):
        if word in FILLER:
            continue
        if word[0].isdigit():
            current += float(word)
        elif word in UNITS:
            current += UNITS[word]
        elif word in SCALES:
            scale = SCALES[word]
            if scale == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * scale
                current = 0
        else:
            return None
        seen = True
    return str(round(total + current)) if seen else None


def value_key(item, value):
    """What two values must share to be the same. Amounts: their digits, with
    any separators and a final .00 ignored ("Rs. 3.850.000.00" = 38,50,000);
    amounts in words or with lakh/crore are turned into a number first.
    Areas: their number. None when there is no number."""
    if item in MONEY:
        text = str(value).translate(str.maketrans("०१२३४५६७८९", "0123456789"))
        plain = re.sub(r"(?<=\d)[,.](?=\d)", "", text)
        # Words count only when no full amount is printed in digits (e.g. not
        # "Rs. 22,45,834 (Twenty Two Lakh ...)") and it is not a rate.
        if (re.search(r"[a-z\u0900-\u097f]{3,}", text, re.I) and not re.search(r"\d{4,}", plain)
                and not re.search(r"\bper\b|प्रति", text, re.I)):
            spoken = words_to_number(re.sub(r"(?<=\d),(?=\d)|/-", "", text))
            if spoken is not None:
                return spoken
        number = re.search(r"\d[\d.,]*", text)
        return re.sub(r"\D", "", re.sub(r"[.,]0{1,2}$", "", number[0].rstrip(".,"))) if number else None
    if item in AREA:
        number = re.search(r"\d+(?:\.\d+)?", squash(value))
        return float(number[0]) if number else None
    return squash(value)


def real_conflicts(conflicts, pages):
    """Split the model's conflicts into (kept, ignored). pages: {number: OCR
    text}; without pages the page check is skipped."""
    kept, ignored = [], []
    for conflict in conflicts:
        values, missing = [], []
        for found in conflict["values"]:
            text = pages.get(found["page"]) if pages else None
            if text is not None and squash(found["value"]) not in squash(text):
                missing.append(f'{found["value"]!r} is not on page {found["page"]}')
            else:
                values.append(found)
        # The value used counts too: one other printed value is a conflict.
        used = [conflict["used_value"]] if conflict.get("used_value") else []
        keys = {value_key(conflict["item"], v) for v in [x["value"] for x in values] + used} - {None}
        if len(keys) >= 2 and values:
            kept.append(dict(conflict, values=values))
        else:
            reason = "; ".join(missing) or ("only one value" if len(conflict["values"]) < 2
                                            else "the same value written differently")
            ignored.append(dict(item=conflict["item"], values=conflict["values"], reason=reason))
    return kept, ignored


# Labels before a khasra/survey number, in English and Hindi. Generic words
# (survey, plot, gata ...) count only with "No."/"number" after them.
KHASRA_LABEL = re.compile(
    r"(?:khasra|khasara)\s*(?:nos?|numbers?)?\.?\s*[:\-]?\s*"
    r"|(?:kh|survey|gata|dag|khata|khewat|plot)\.?\s*(?:nos?|numbers?)\.?\s*[:\-]?\s*"
    r"|(?:खसरा|ख़सरा)\s*(?:नं|नम्बर|नंबर|संख्या)?\.?\s*[:\-]?\s*"
    r"|(?:सर्वे|गाटा)\s*(?:नं|नम्बर|नंबर|संख्या)\.?\s*[:\-]?\s*", re.I)
# Words just before the label that show the number is not this deed's
# property: ownership history, a person's address, or a neighbour on a boundary.
NOT_PROPERTY = re.compile(r"vide|purchased|previous|earlier|registered as|by virtue of|acquired|"
                          r"r/o|resident|residing|address|s/o|w/o|d/o|"
                          r"north|south|east|west|boundar|adjoin|"
                          r"पूर्व|पश्चिम|उत्तर|दक्षिण|पहले|खरीदी|निवासी|पता", re.I)
# A survey number: "26//7/1 min", "10 min", "184-C", "558". Not an area ("83.61 sqm").
SURVEY = re.compile(r"\d+(?:\s*/+\s*\d+)*(?:\s*/?\s*min\b)?(?:-[a-z])?(?!\s*[.,]\d)", re.I)


def survey_key(value):
    """The survey number itself: printed areas ("(4-16)"), words after it,
    "min", spaces and a doubled slash ("26//7" = "26/7") do not matter."""
    found = SURVEY.match(str(value).strip())
    if not found:
        return None
    key = re.sub(r"\s+|\bmin\b", "", found[0].lower())
    return re.sub(r"/+", "/", key).strip("/") or None


def printed_khasras(text):
    """Khasra numbers each page states after a khasra/survey label for the
    property itself. Yields (printed text, keys)."""
    for label in KHASRA_LABEL.finditer(text):
        rest = text[label.end():label.end() + 160]
        if not rest[:1].isdigit() or NOT_PROPERTY.search(text[max(0, label.start() - 60):label.start()]):
            continue
        printed = re.split(r"[\r\n;]|,\s*(?!\d)", rest, maxsplit=1)[0]
        keys = {survey_key(part) for part in re.split(r",\s*(?=\d)", printed)} - {None}
        if keys:
            yield printed.strip(" ,.;"), keys


def khasra_conflicts(fields_used, first, last, pages, reported):
    """Pages first..last (one deed only) that print a khasra the deed does not
    use. reported: pages the model already listed for khasra_number."""
    used = {survey_key(k) for k in fields_used} - {None}
    if not used or not pages:
        return []
    found = []
    for number in range(first, last + 1):
        if number in reported or number not in pages:
            continue
        for printed, keys in printed_khasras(pages[number]):
            if keys - used:
                found.append(dict(item="khasra_number", values=[dict(value=printed, page=number)],
                                  used_value=", ".join(fields_used),
                                  reason=f"Page {number} of this deed prints a different khasra/survey "
                                         "number than the one used.",
                                  found_by="python"))
                break
    return found


def edit_distance(a, b):
    """Number of single-character changes between two strings (Levenshtein)."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def id_key(value):
    """An identifier as compared: upper case, no spaces, dots or dashes."""
    return re.sub(r"[\s.\-/]", "", str(value)).upper()


def certificate_conflicts(certificates, others, first, last, pages, reported):
    """Pages first..last (one deed only) that print a number one or two
    characters away from one of this deed's certificate numbers: an OCR or
    typing variant. Works for any stamp format, because it compares by
    similarity, not by a fixed pattern. Numbers of other deeds are skipped
    (the duplicate check covers them), and so are pages already reported."""
    mine = {id_key(c): c for c in certificates if len(id_key(c)) >= 10}
    if not mine or not pages:
        return []
    found, seen = [], set()
    for number in range(first, last + 1):
        if number in reported or number not in pages:
            continue
        text = pages[number]
        # Whole words ("IN-DL123...") and numbers split by spaces ("IN-DL 1234 5678 ...").
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{8,30}[A-Za-z0-9]", text) + \
            re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*(?:[ \t]+\d[A-Za-z0-9\-]*)+", text)
        for token in tokens:
            key = id_key(token)
            if key in mine or key in others or key in seen or sum(ch.isdigit() for ch in key) < 6:
                continue
            close = [c for c in mine if abs(len(c) - len(key)) <= 1 and edit_distance(c, key) <= 2]
            if close:
                seen.add(key)
                found.append(dict(item="stamp_certificate_numbers",
                                  values=[dict(value=token.strip(), page=number)], used_value=mine[close[0]],
                                  reason=f"Page {number} of this deed prints a certificate number that "
                                         "differs by one or two characters; check the scan.",
                                  found_by="python"))
    return found


def other_amounts(kept, ignored, fields):
    """An amount conflict value that equals another amount field of the same
    deed (e.g. the circle-rate value listed under consideration_amount) is that
    field, not a second value: drop it, and the conflict if one value is left."""
    rate = fields.get("circle_rate_per_area") or {}
    others = {k: fields.get(k) for k in MONEY if k != "circle_rate_per_area"} | {"circle_rate_per_area": rate.get("amount")}
    still = []
    for conflict in kept:
        item = conflict["item"]
        if item not in MONEY or not conflict.get("used_value"):
            still.append(conflict)
            continue
        used = value_key(item, conflict["used_value"])
        known = {value_key(item, v) for k, v in others.items() if k != item and v is not None} - {None, used}
        values = [v for v in conflict["values"] if value_key(item, v["value"]) not in known]
        if len({value_key(item, v["value"]) for v in values} | {used} - {None}) >= 2:
            still.append(dict(conflict, values=values))
        else:
            ignored.append(dict(item=item, values=conflict["values"],
                                reason="the other value is another amount field of this deed"))
    return still


DIGIT_AMOUNT = re.compile(r"\d{1,3}(?:[,.]\d{2,3})+(?:\.\d{1,2})?|\d{4,}(?:\.\d{1,2})?")
WORD_AMOUNT = re.compile(r"(?:\b(?:%s)\b[\s-]*)+" % "|".join(sorted(
    set(ONES) | set(TENS) | {s for s in SCALES if s.isascii()} | {"and"}, key=len, reverse=True)), re.I)
CHECKED_AMOUNTS = ("selling_price", "consideration_amount", "circle_rate_amount")


def amount_digits(text):
    """'66,00,000' / '6,600,000.00' / '66.00.000' -> '6600000'."""
    text = re.sub(r"[.,]\d{1,2}$", "", text) if re.search(r"\d[.,]\d{3}[.,]\d{1,2}$|^\d+[.,]\d{1,2}$", text) else text
    return re.sub(r"\D", "", text).lstrip("0")


def printed_amounts(text):
    """Every amount printed on a page, as digits: in Indian or international
    format, and in English words ('Sixty Six Lakh' -> 6600000)."""
    found = {amount_digits(m) for m in DIGIT_AMOUNT.findall(text)}
    for words in WORD_AMOUNT.findall(text):
        if re.search(r"hundred|thousand|lakh|lac|crore|million", words, re.I):
            number = words_to_number(words)
            if number:
                found.add(number)
    return found - {""}


def check_amounts(fields, first, last, pages):
    """Each amount field must be printed on this deed's own pages (first..last).
    A value 10 times too large or too small (a lost or extra zero, e.g.
    66,00,000 written as 66000000) is corrected when only the corrected value is
    printed. Returns (doubts, conflicts)."""
    if not pages:
        return [], []
    printed = {}
    for number in range(first, last + 1):
        for amount in printed_amounts(pages.get(number, "")):
            printed.setdefault(amount, number)
    doubts, conflicts = [], []
    for item in CHECKED_AMOUNTS:
        value = fields.get(item)
        if value is None or value != int(value) or str(int(value)) in printed:
            continue
        value = int(value)
        fixes = [v for v in (value * 10, value // 10, value * 100, value // 100)
                 if str(v) in printed and v and v != value and (v * 100 == value or v * 10 == value
                                                               or value * 10 == v or value * 100 == v)]
        if len(fixes) == 1:
            fields[item] = fixes[0]
            doubts.append(f"{item}: the model wrote {value}, which is not printed on this deed's pages; "
                          f"changed to {fixes[0]}, printed on page {printed[str(fixes[0])]} (a zero was "
                          "added or lost).")
        else:
            conflicts.append(dict(item=item, values=[dict(value=str(value), page=None)], used_value=str(value),
                                  reason=f"This amount is not printed on pages {first}-{last} of this deed, "
                                         "in digits or in words. Check it against the scan.",
                                  found_by="python"))
    return doubts, conflicts


def bare_key(value):
    """survey_key after a leading label: "KH NO-558 MIN" -> "558"."""
    text = str(value).strip()
    label = KHASRA_LABEL.match(text)
    return survey_key(text[label.end():] if label else text)


def drop_conflict_khasras(deed, kept):
    """A khasra the model lists in a khasra conflict but did not use is another
    reading of the same item, not a second survey number: take it out of the
    field and say so in doubts (it stays in conflicts.json)."""
    khasras = deed["fields"]["khasra_number"]
    for conflict in kept:
        if conflict["item"] != "khasra_number" or not conflict.get("used_value"):
            continue
        used = {bare_key(p) for p in re.split(r",\s*(?=\d)", conflict["used_value"])} - {None}
        other = {bare_key(v["value"]) for v in conflict["values"]} - used - {None}
        dropped = [k for k in khasras if bare_key(k) in other]
        if used and dropped:
            khasras = [k for k in khasras if k not in dropped]
            deed["doubts"] = deed["doubts"] + [f"Removed {', '.join(dropped)} from khasra_number: it is the "
                                               "conflicting reading, not the value used (see conflicts)."]
    deed["fields"]["khasra_number"] = khasras


def clean_registrations(numbers):
    """'7,825' -> '7825' (only thousands commas go; '1234/2023' stays), and
    the same number twice is kept once."""
    cleaned = [re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", str(n)).strip() for n in numbers]
    return list(dict.fromkeys(cleaned))


def validate_deeds(deeds, last_page, pages):
    """Apply the existing field checks in order and return conflicts per deed."""
    for deed in deeds:
        deed["checklist"]["registration_numbers"] = clean_registrations(deed["checklist"]["registration_numbers"])
    checked = [real_conflicts(d.get("conflicts", []), pages) for d in deeds]
    checked = [(other_amounts(kept, ignored, d["fields"]), ignored) for d, (kept, ignored) in zip(deeds, checked)]
    for deed, (kept, _) in zip(deeds, checked):
        drop_conflict_khasras(deed, kept)
    amount_conflicts = []
    for i, deed in enumerate(deeds):
        end = deeds[i + 1]["start_page"] - 1 if i + 1 < len(deeds) else last_page
        doubts, found = check_amounts(deed["fields"], deed["start_page"], end, pages)
        deed["doubts"] = list(deed.get("doubts", [])) + doubts
        amount_conflicts.append(found)
    return checked, amount_conflicts


def conflict_report(source_name, final, deeds, checked, pages=None, extra=None):
    """Collect conflicting values per deed. Report only."""
    certificate_count = Counter(c for d in deeds for c in set(d["checklist"]["stamp_certificate_numbers"]))
    report = dict(source=source_name, total_conflicts=0, deeds={}, ignored=[])
    for i, (deed, (kept, ignored)) in enumerate(zip(deeds, checked), 1):
        report["ignored"] += [dict(entry, deed=f"NEW SALE DEED {i}") for entry in ignored]
        found = [dict(c, found_by="model") for c in kept] + (extra[i - 1] if extra else [])
        registrations = deed["checklist"]["registration_numbers"]
        if len(set(registrations)) > 1:
            found.append(dict(item="registration_numbers", values=registrations, used_value=None,
                              reason="A deed should have one registration number.",
                              found_by="python"))
        for number in deed["checklist"]["stamp_certificate_numbers"]:
            if certificate_count[number] > 1:
                found.append(dict(item="stamp_certificate_numbers", values=[number], used_value=number,
                                  reason="This certificate number is also listed in another deed.",
                                  found_by="python"))
        span = final[f"NEW SALE DEED {i}"]["pages"]
        reported = {v["page"] for c in kept if c["item"] == "khasra_number" for v in c["values"]}
        found += khasra_conflicts(deed["fields"]["khasra_number"], span["start"], span["end"],
                                  pages, reported)
        certificates = deed["checklist"]["stamp_certificate_numbers"]
        others = {id_key(c) for d in deeds if d is not deed for c in d["checklist"]["stamp_certificate_numbers"]}
        noted = {v["page"] for c in kept if c["item"] == "stamp_certificate_numbers" for v in c["values"]
                 if isinstance(v, dict)}
        found += certificate_conflicts(certificates, others, span["start"], span["end"], pages, noted)
        if found:
            name = f"NEW SALE DEED {i}"
            report["deeds"][name] = dict(pages=final[name]["pages"], conflicts=found)
            report["total_conflicts"] += len(found)
    return report
