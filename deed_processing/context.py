"""Build each request from the target OCR pages, overlap and prior deed records."""
from .pages import entries
from .schemas import SaleFields, empty_deed


def empty_fields():
    return SaleFields.model_validate(empty_deed()).model_dump()


def carried(deeds):
    """What the next batch needs: the open (last) deed in full, and only the
    identifiers of the earlier deeds, so that it never reuses them."""
    if not deeds:
        return {}
    *earlier, open_deed = deeds
    return dict(open_deed=open_deed, next_deed_number=open_deed["deed_number"] + 1,
                earlier_deeds=[dict(deed_number=d["deed_number"], start_page=d["start_page"],
                                    end_page=d["end_page"],
                                    stamp_certificate_numbers=d["checklist"]["stamp_certificate_numbers"],
                                    registration_numbers=d["checklist"]["registration_numbers"])
                               for d in earlier])


def build_payload(pages, targets, overlap, deeds):
    """Keep prior decisions out of the target list and start new fields empty."""
    return dict(
        targets=entries(pages, targets),
        required_decision_pages=targets,
        overlap_pages=entries(pages, overlap),
        previous_result=carried(deeds),
        empty_field_template=empty_fields(),
    )
