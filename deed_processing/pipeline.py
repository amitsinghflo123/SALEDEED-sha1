"""One combined request per ten new pages, followed by targeted verification."""
import hashlib
import json
from collections import Counter
from pathlib import Path

from .pages import BATCH_SIZE, OVERLAP, batches, entries, read_pages, save
from .schemas import Batch, empty_deed
from .transactions import context, rebuild

def fingerprint(pages, model):
    digest = hashlib.sha256(json.dumps([model, pages], ensure_ascii=False).encode())
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def request_batch(request, payload, diagnostics=None):
    """Match by page ID, never by position. Context pages cannot change the ledger."""
    expected = [p["page"] for p in payload["targets"]]
    payload["required_decision_pages"] = expected
    result = Batch.model_validate(request(payload))
    received = [d.page for d in result.decisions]
    counts = Counter(received)
    missing = [n for n in expected if not counts[n]]
    duplicates = [n for n in expected if counts[n] > 1]
    extra = sorted(set(received) - set(expected))
    if received != expected and diagnostics is not None:
        diagnostics.append(dict(mode=payload["mode"], expected=expected, received=received,
                                missing=missing, duplicates=duplicates, extra=extra))
    if payload["mode"] != "verify" and (missing or duplicates or extra):
        raise ValueError(f"Invalid batch coverage: missing={missing}, duplicates={duplicates}, extra={extra}")
    unique = {d.page: d for d in result.decisions if counts[d.page] == 1}
    return [unique[n] for n in expected if n in unique]


def make_payload(pages, previous, targets, decisions):
    return dict(mode="joint", previous_pages=entries(pages, previous), targets=entries(pages, targets),
                active_json=context(decisions, pages), empty_field_template=empty_deed())


def verify(request, pages, decisions, issues, checkpoint, diagnostics):
    """Only revisit flagged decisions. Keep context pages read-only."""
    numbers = list(pages)
    for i in range(0, len(numbers), BATCH_SIZE):
        targets = [n for n in numbers[i:i+BATCH_SIZE] if n in issues]
        if not targets:
            continue
        start = numbers.index(targets[0])
        stop = numbers.index(targets[-1])+1
        payload = make_payload(pages, numbers[max(0,start-OVERLAP):start], targets, decisions[:start])
        extra = [n for n in numbers[start:stop+OVERLAP] if n not in targets]
        payload.update(mode="verify", issues={str(n): issues[n] for n in targets},
                       prior_decisions=[d.model_dump() for d in decisions[start:stop] if d.page in targets],
                       context_only=[dict(page=n, ocr=pages[n]) for n in extra])
        corrections = request_batch(request, payload, diagnostics)
        revised = list(decisions)
        for item in corrections:
            index = numbers.index(item.page)
            old = decisions[index]
            before = {(c.field, c.value) for c in old.claims}
            after = {(c.field, c.value) for c in item.claims}
            if before - after:
                item.review.append("Verification removed or changed claims. Check original batch evidence.")
            revised[index] = item
        rebuild(revised, pages)
        decisions[:] = revised
        accepted = [d.page for d in corrections]
        checkpoint(accepted)
        if accepted != targets:
            pending = sorted(set(targets) - set(accepted))
            print(f"Missing or duplicate verification decisions for pages {pending}. Kept pending.")
        print(f"Checked {len(accepted)} of {len(targets)} verification targets", flush=True)


def export(folder, pages, decisions, model):
    groups, held, issues = rebuild(decisions, pages)
    if [d.page for d in decisions] != list(pages):
        raise ValueError("Not all input pages processed")
    missing = sorted(set(range(1, max(pages)+1))-set(pages))
    final = folder/"final"
    final.mkdir(exist_ok=True)
    summary, evidence, ready, candidates = [], {}, [], []
    for group in groups:
        name, nums = group["deed_id"], group["pages"]
        provisional = group["provisional"]
        destination = folder/"provisional" if provisional else final
        destination.mkdir(exist_ok=True)
        save(destination/f"{name}.json", group["fields"])
        if provisional:
            candidates.append(group["fields"])
        else:
            ready.append(group["fields"])
        text = "".join(f"--- ORIGINAL PAGE {n} ---\n{pages[n]}\n\n" for n in nums)
        (folder/f"{name}.txt").write_bytes(text.encode())
        summary.append(dict(deed_id=name, start_page=nums[0], end_page=nums[-1],
                            assigned_pages=nums, requires_review=group["requires_review"],
                            boundary_source="model",
                            provisional=provisional, output_file=f"{destination.name}/{name}.json"))
        evidence[name] = [dict(page=r["page"], **r["claim"].model_dump()) for r in group["evidence"]]
    save(folder/"split_review.json", dict(issues=issues, evidence=evidence,
                                          decisions=[d.model_dump() for d in decisions]))
    save(folder/"gis_ready.json", ready)
    if candidates:
        save(folder/"provisional.json", candidates)
    if not ready:
        print(f"REVIEW REQUIRED: no exportable deeds. {len(candidates)} provisional, "
              f"{len(held)} held pages. Inspect split_review.json.")
    save(folder/"deeds_split.json", dict(model=model, total_input_pages=len(pages),
         total_detected_deeds=len(groups), deeds=summary, unassigned_pages=held,
         exported_deeds=len(ready), provisional_deeds=len(candidates),
         missing_pages=missing, requires_review=bool(issues or missing or held or not groups)))


def run(source, folder, model, request, resume=False):
    pages = read_pages(source)
    signature = fingerprint(pages, model)
    path = folder/"checkpoint.json"
    folder.mkdir(parents=True, exist_ok=True)
    state = dict(signature=signature, decisions=[], verified=[], original_batches=[])
    if resume:
        state = json.loads(path.read_text(encoding="utf-8"))
        if state["signature"] != signature:
            raise ValueError("Input, model or code changed. Use a new output directory.")
    elif any(folder.iterdir()):
        raise ValueError("Choose an empty output directory or use --resume")
    decisions = Batch.model_validate({"decisions": state["decisions"]}).decisions
    if [d.page for d in decisions] != list(pages)[:len(decisions)]:
        raise ValueError("Checkpoint does not match input order")
    diagnostics = state.setdefault("coverage_diagnostics", [])

    def checkpoint(verified):
        state["active_json"] = context(decisions, pages)
        state["decisions"] = [d.model_dump() for d in decisions]
        state["verified"].extend(verified)
        save(path, state)

    if not resume:
        checkpoint([])
    for previous, targets in batches(list(pages)):
        if decisions and targets[-1] <= decisions[-1].page:
            continue
        payload = make_payload(pages, previous, targets, decisions)
        try:
            block = request_batch(request, payload, diagnostics)
        except ValueError:
            checkpoint([])
            raise
        decisions.extend(block)
        state["original_batches"].append([d.model_dump() for d in block])
        checkpoint([])
        print(f"Validated {len(decisions)} of {len(pages)} input pages", flush=True)

    if "verification_plan" not in state:
        _, _, issues = rebuild(decisions, pages)
        state["verification_plan"] = {str(n): notes for n, notes in issues.items()}
        checkpoint([])
    pending = {int(n): notes for n, notes in state["verification_plan"].items()
               if int(n) not in state["verified"]}
    verify(request, pages, decisions, pending, checkpoint, diagnostics)
    remaining = sorted(set(pending) - set(state["verified"]))
    if remaining:
        print(f"Verification incomplete for {remaining}. Checkpoint saved. "
              "Review coverage_diagnostics before resuming. No final files published.")
        return folder
    export(folder, pages, decisions, model)
    return folder
