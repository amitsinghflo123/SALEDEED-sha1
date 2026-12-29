"""Compute page ranges and write final_output.json, conflicts.json and a console summary."""
from .pages import save
from .validation import conflict_report, validate_deeds


def write_report(folder, source_name, model, total_pages, last, last_page=None, pages=None):
    """last_page: the highest page number sent; differs from total_pages when
    only some pages (e.g. 30-44) were chosen. pages: {number: OCR text}, used
    to check that each conflict value is printed on the page it names."""
    deeds = sorted(last.get("deeds", []), key=lambda d: d["start_page"])
    checked, amount_conflicts = validate_deeds(deeds, last_page or total_pages, pages)
    final = dict(source=source_name, model=model, total_pages=total_pages, total_deeds=len(deeds))
    for i, deed in enumerate(deeds, 1):
        # The model reliably finds starts but often stops end_page early. A deed
        # always runs to the page before the next deed (or the last page).
        end = deeds[i]["start_page"] - 1 if i < len(deeds) else (last_page or total_pages)
        final[f"NEW SALE DEED {i}"] = dict(
            pages=dict(start=deed["start_page"], end=end, count=end - deed["start_page"] + 1),
            why_new_deed=deed["why_new_deed"],
            signals=deed["signals"],
            checklist=deed["checklist"],
            fields=deed["fields"],
            conflicts=len(checked[i - 1][0]),
            doubts=deed["doubts"])
    conflicts = conflict_report(source_name, final, deeds, checked, pages, amount_conflicts)
    for name, entry in conflicts["deeds"].items():  # model and Python conflicts together
        final[name]["conflicts"] = len(entry["conflicts"])
    save(folder/"final_output.json", final)
    save(folder/"conflicts.json", conflicts)
    print_summary(folder, final, conflicts)
    return final


def print_summary(folder, final, conflicts):
    print("\nFINAL OUTPUT", flush=True)
    for i in range(1, final["total_deeds"] + 1):
        name = f"NEW SALE DEED {i}"
        deed = final[name]
        check = deed["checklist"]
        found = len(conflicts["deeds"].get(name, {}).get("conflicts", []))
        print(f"{name}: pages {deed['pages']['start']}-{deed['pages']['end']} | "
              f"certificate {', '.join(check['stamp_certificate_numbers']) or '-'} | "
              f"registration {', '.join(check['registration_numbers']) or '-'} | "
              f"conflicts {found}", flush=True)
        print(f"    why: {deed['why_new_deed']}", flush=True)
    print(f"Saved {folder/'final_output.json'}", flush=True)
    print(f"Saved {folder/'conflicts.json'} ({conflicts['total_conflicts']} conflicts)", flush=True)
