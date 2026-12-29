"""Preserve closed deeds, update the open deed and number new deeds in page order."""


def merge_deeds(earlier, latest, read_before=None):
    """Add one batch answer to the deeds found so far. Deeds are told apart by
    their pages, not by the model's numbers. read_before: the last page read
    before this batch (default: the open deed's end_page).
    - Earlier (closed) deeds stay exactly as they were; a closed deed the
      answer repeats is ignored, so a finished deed is never rewritten.
    - The open (last) deed is replaced by the answer's version of it (a deed
      starting between its start and read_before, or keeping its number with
      an earlier start); if the answer forgot it, it is kept unchanged.
    - Deeds starting after read_before are new, whatever number they carry.
    All deeds are renumbered 1, 2, 3 ... in page order."""
    if not earlier:
        fresh = list(latest)
    else:
        *closed, open_deed = earlier
        last_read = open_deed["end_page"] if read_before is None else read_before
        start = open_deed["start_page"]
        new = [d for d in latest if d["start_page"] > last_read]
        updates = [d for d in latest if start <= d["start_page"] <= last_read
                   or (d["start_page"] < start and d["deed_number"] == open_deed["deed_number"])]
        fresh = closed + (updates or [open_deed]) + new
    merged = sorted(fresh, key=lambda d: (d["start_page"], d["deed_number"]))
    return [dict(d, deed_number=n) for n, d in enumerate(merged, 1)]
