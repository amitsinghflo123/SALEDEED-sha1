"""Build and present the OpenAI-only final output.
Final JSON generation """
from .pages import save
from .validation import check_fields, verify_identifiers


def write_report(folder, source_name, model, pages, ranges, unassigned, results):
    identifiers = verify_identifiers(results, ranges, pages)

    final = dict(source=source_name, model=model, total_pages=len(pages), total_deeds=len(ranges))
    for i, (nums, result, idents) in enumerate(zip(ranges, results, identifiers), 1):
        text = "\n".join(pages[n] for n in nums)
        verified = {kind: [x["value"] for x in idents if x["verified"] and x["kind"] == kind]
                    for kind in ("stamp_certificate", "registration")}
        problems = [f"{x['kind']} {x['value']}: {x['problem']}" for x in idents if not x["verified"]]
        problems += [f"no verified {kind} number" for kind, values in verified.items() if not values]
        unchecked = check_fields(result["fields"], text)
        problems += [f"{key} not found in this deed's pages" for key in unchecked]
        weak = [n for n in nums if "[unreliable ocr" in pages[n].lower()
                or "[no text recognized]" in pages[n].lower()]
        problems += [f"unreliable OCR on page {n}" for n in weak]
        final[f"NEW DEED {i}"] = dict(
            pages=dict(start=nums[0], end=nums[-1], count=len(nums)),
            stamp_certificate=verified["stamp_certificate"],
            registration_number=verified["registration"],
            fields=result["fields"],
            review=problems,
            model_doubts=result["doubts"],
            requires_review=bool(problems or result["doubts"]))
    final["unassigned_pages"] = unassigned
    final["requires_review"] = bool(unassigned or not ranges or any(
        final[f"NEW DEED {i}"]["requires_review"] for i in range(1, len(ranges) + 1)))
    save(folder/"final_output.json", final)

    print_summary(folder, final)
    return final


def print_summary(folder, final):
    unassigned = final["unassigned_pages"]
    print("\nFINAL OUTPUT", flush=True)
    for i in range(1, final["total_deeds"] + 1):
        deed = final[f"NEW DEED {i}"]
        print(f"NEW DEED {i}: pages {deed['pages']['start']}-{deed['pages']['end']} | "
              f"certificate {', '.join(deed['stamp_certificate']) or '-'} | "
              f"registration {', '.join(deed['registration_number']) or '-'} | "
              f"{'REVIEW' if deed['requires_review'] else 'OK'}", flush=True)
    if unassigned:
        print(f"Unassigned pages: {unassigned}", flush=True)
    print(f"Saved {folder/'final_output.json'}", flush=True)
