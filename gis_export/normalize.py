"""final_output.json -> one GIS-ready record per sale deed (no LLM, no network).

    python main.py --stage gis --input-dir "output\\openai_only\\<run>"

Writes gis_output.json (full records) and gis_output.geojson (one Feature per
deed, for web maps) next to final_output.json. Geometry stays null until a
khasra (cadastral) map is joined: the join keys are state, tehsil, village_key
and khasra_key. Nothing is guessed: a value that cannot be read with certainty
stays null and the original text is kept beside it.
"""
import re
from datetime import date

ACRE_SQM = 4046.8564224
SQ_YD_SQM = 0.83612736
# Local land units differ by state. Delhi: 1 acre = 4.8 bigha = 96 biswa
# (the deeds' own circle-rate sums use "53,00,000 / 96" per biswa).
# Add a state here only from an official rule; unknown states give area_sqm null.
STATE_UNITS = {"Delhi": {"bigha": ACRE_SQM / 4.8, "biswa": ACRE_SQM / 96}}
RATE_UNITS = [(r"acre", "acre"), (r"hect", "hectare"), (r"sq\.?\s*(?:m|mtr|meter|metre)", "sq_m"),
              (r"sq\.?\s*(?:yd|yard)", "sq_yd"), (r"sq\.?\s*(?:ft|feet)", "sq_ft"), (r"biswa", "biswa"),
              (r"bigha", "bigha")]
KHASRA_LABEL = re.compile(r"^\s*(?:khasra|kh)\.?\s*(?:nos?|numbers?)?\.?\s*[:.-]?\s*", re.I)


def slug(text):
    """Join key for names spelt differently: 'VILLAGE RAM NAGAR' = 'Ramnagar'."""
    text = re.sub(r"\b(?:village|vill|gram|revenue estate of)\b\.?", " ", str(text or ""), flags=re.I)
    return re.sub(r"[^a-z0-9\u0900-\u097f]", "", text.lower()) or None


def place_name(text):
    text = re.sub(r"^\s*(?:village|vill)\.?\s+", "", str(text or "").strip(), flags=re.I)
    return text.title() if text.isupper() else text or None


def find_state(*texts):
    joined = " ".join(t for t in texts if t).lower()
    return "Delhi" if re.search(r"\bdelhi\b", joined) else None


def find_tehsil(*texts):
    for text in texts:
        match = re.search(r"\btehsil\b\s*[-:]?\s*([A-Za-z][A-Za-z ]{1,30}?)(?=\s*(?:,|\.|$|\bnew\b|\bdelhi\b|\bdistrict\b))",
                          text or "", re.I)
        if match:
            return match[1].strip().title()
    return None


def area_sqm(bigha, biswa, state):
    units = STATE_UNITS.get(state)
    if not units or (bigha is None and biswa is None):
        return None
    return round((bigha or 0) * units["bigha"] + (biswa or 0) * units["biswa"], 2)


def parse_khasra(text, state):
    # khasra_key joins the map: spaces dropped and "26//7" (rectangle//killa) = "26/7".
    """'963/1 Min (1-7)' -> one parcel; '963 & 969 (5-00)' -> two parcels that
    share one area (area fields stay null, shared_with names the other)."""
    raw = str(text)
    body = KHASRA_LABEL.sub("", raw)
    inside = re.search(r"\(([^)]*)\)", body)
    area_text = inside[1].strip() if inside else None
    body = re.sub(r"\([^)]*\)", " ", body)
    partial = bool(re.search(r"\bmin\b|(?<=\d)min\b", body, re.I))
    body = re.sub(r"\s*\bmin\b|(?<=\d)min\b", " ", body, flags=re.I)
    numbers = [n.strip(" /") for n in re.split(r"&|,|\band\b", body) if re.search(r"\d", n)]
    bigha = biswa = sqm = None
    if area_text:
        pair = re.fullmatch(r"(\d+)\s*-\s*(\d+)", area_text)
        yards = re.search(r"([\d.,]+)\s*sq\.?\s*(?:yd|yard)", area_text, re.I)
        metres = re.search(r"([\d.,]+)\s*sq\.?\s*(?:m|mtr|meter|metre)", area_text, re.I)
        if pair:
            bigha, biswa = int(pair[1]), int(pair[2])
            sqm = area_sqm(bigha, biswa, state)
        elif yards:
            sqm = round(float(yards[1].replace(",", "")) * SQ_YD_SQM, 2)
        elif metres:
            sqm = round(float(metres[1].replace(",", "")), 2)
    shared = len(numbers) > 1
    return [dict(khasra=n, khasra_key=re.sub(r"/+", "/", re.sub(r"\s+", "", n)), partial=partial, as_printed=raw,
                 area_text=area_text, bigha=None if shared else bigha, biswa=None if shared else biswa,
                 area_sqm=None if shared else sqm,
                 shared_with=[m for m in numbers if m != n] if shared else [])
            for n in numbers]


def rate_unit(unit):
    """'PER ACRE' -> 'acre'. A unit with its own count ('per 96 Biswas') is not
    one unit: it stays null and circle_rate_unit_as_printed keeps it."""
    if unit and re.search(r"\d", unit):
        return None
    for pattern, name in RATE_UNITS:
        if unit and re.search(pattern, unit, re.I):
            return name
    return None


def deed_record(name, deed, source, number):
    f, check = deed["fields"], deed["checklist"]
    texts = (f.get("property_address"), f.get("village"))
    state = find_state(*texts)
    certificates = check.get("stamp_certificate_numbers") or []
    rate = f.get("circle_rate_per_area") or {}
    conflicts = deed.get("conflicts") or 0
    doubts = deed.get("doubts") or []
    return dict(
        deed_id=certificates[0] if certificates else f"{source}#{number}",
        source_document=source, deed_number=number, label=name,
        pages=dict(start=deed["pages"]["start"], end=deed["pages"]["end"]),
        registration_numbers=check.get("registration_numbers") or [],
        stamp_certificates=certificates,
        deed_date=f.get("sale_deed_date"),
        location=dict(state=state, district=None, tehsil=find_tehsil(*texts),
                      village=place_name(f.get("village")), village_key=slug(f.get("village")),
                      property_address=f.get("property_address")),
        parties=[dict(role=role, name=p.get("name"), represented_by=p.get("represented_by"))
                 for role, key in (("seller", "seller_name"), ("buyer", "buyer_name"))
                 for p in f.get(key) or []],
        buyer_address=f.get("buyer_address"),
        parcels=[p for k in f.get("khasra_number") or [] for p in parse_khasra(k, state)],
        area_sold=dict(bigha=f.get("bigha"), biswa=f.get("biswa"),
                       area_sqm=area_sqm(f.get("bigha"), f.get("biswa"), state)),
        money=dict(selling_price_inr=f.get("selling_price"), consideration_inr=f.get("consideration_amount"),
                   circle_rate_inr=rate.get("amount"), circle_rate_unit=rate_unit(rate.get("unit")),
                   circle_rate_unit_as_printed=rate.get("unit"), circle_value_inr=f.get("circle_rate_amount")),
        land_use=(f.get("intended_land_use") or "").strip().lower() or None,
        review=dict(status="needs_review" if conflicts or doubts else "ok", conflicts=conflicts, doubts=doubts),
    )


def build(final):
    source = final.get("source")
    records = [deed_record(name, deed, source, int(name.rsplit(" ", 1)[1]))
               for name, deed in final.items() if name.startswith("NEW SALE DEED ")]
    return dict(format="sale-deed-gis/1", source_document=source, model=final.get("model"),
                created=date.today().isoformat(), total_deeds=len(records), deeds=records)


def geojson(gis):
    """One Feature per deed. Party names and addresses are left out on purpose:
    the map layer can be shared; full records stay in the JSON and database."""
    features = []
    for d in gis["deeds"]:
        features.append(dict(type="Feature", id=d["deed_id"], geometry=None, properties=dict(
            deed_id=d["deed_id"], source_document=d["source_document"], deed_date=d["deed_date"],
            registration_no=", ".join(d["registration_numbers"]) or None,
            state=d["location"]["state"], tehsil=d["location"]["tehsil"], village=d["location"]["village"],
            village_key=d["location"]["village_key"],
            khasra=", ".join(p["khasra"] for p in d["parcels"]) or None,
            area_sqm=d["area_sold"]["area_sqm"], consideration_inr=d["money"]["consideration_inr"],
            circle_value_inr=d["money"]["circle_value_inr"], land_use=d["land_use"],
            review_status=d["review"]["status"])))
    return dict(type="FeatureCollection", features=features)
