"""Local web viewer for the sale deed pipeline.

    python web_app.py        then open http://127.0.0.1:8000

1. OCR pages: upload and view a PDF, start PaddleOCR-VL, GLM-OCR or Qwen3-VL OCR on it,
   and read each page's OCR text next to the scanned page.
2. Send to OpenAI: tick the OCR pages to send, then start an OpenAI-only run.
3. Results: final_output.json and conflicts.json, one card per sale deed.

Listens on this computer only. Runs start the existing command-line programs
(main.py, qwen_ocr.py) in the background, one run at a time, so all their rules
still apply. Nothing goes to OpenAI unless the upload box is ticked for that run.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Literal

import pymupdf
import uvicorn
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from deed_processing.pages import fresh_folder
from paddle_ocr.config import DPI_CHOICES

ROOT = Path(__file__).resolve().parent
INPUT = ROOT / "input"
OUTPUT = ROOT / "output"
ENGINES = {"paddle": OUTPUT, "glm": OUTPUT / "glm_ocr", "qwen": OUTPUT / "qwen_ocr"}  # where each OCR writes page folders
RESULTS = OUTPUT / "openai_only"
SELECTED = OUTPUT / "selected_pages"  # copies of the pages chosen for an OpenAI run
LOGS = OUTPUT / "web_logs"
PAGE_FILE = re.compile(r"page_(\d+)\.txt", re.I)
MAX_UPLOAD = 300 * 1024 * 1024  # bytes

app = FastAPI(title="Sale deed viewer")
job = {}  # the single background run: process, log file, label, start time


# ---------- helpers ----------

def inside(base, name):
    """base/name, refusing names that point outside base or do not exist."""
    path = (base / name).resolve()
    if path.parent != base.resolve() or not path.exists():
        raise HTTPException(404, f"Not found: {name}")
    return path


def page_files(folder):
    """{page number: path} for page_NNN.txt files, in page order."""
    found = ((int(m[1]), p) for p in folder.iterdir() if (m := PAGE_FILE.fullmatch(p.name)))
    return dict(sorted(found))


def page_notes(folder):
    """{page number: note} from the review.txt GLM-OCR writes next to its pages."""
    path = folder / "review.txt"
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    return {int(n): note for n, note in re.findall(r"^Page (\d+): (.+)$", text, re.M)}


def ocr_folders(engine):
    base = ENGINES[engine]
    if not base.is_dir():
        return []
    return [dict(name=d.name, pages=len(files), pdf=pdf_for(d.name)) for d in sorted(base.iterdir())
            if d.is_dir() and (files := page_files(d))]


def pdf_for(folder_name):
    """The PDF in input/ that an OCR folder came from: "SALE DEED.3" -> "SALE DEED.pdf"."""
    for stem in (folder_name, re.sub(r"\.\d+$", "", folder_name)):
        if (INPUT / f"{stem}.pdf").is_file():
            return f"{stem}.pdf"
    return None


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def start(label, args):
    if job and job["process"].poll() is None:
        raise HTTPException(409, "Another run is still going. Wait for it or stop it.")
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f"{time.strftime('%Y%m%d-%H%M%S')}.log"
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen([sys.executable, *args], cwd=ROOT, env=env,
                                   stdout=out, stderr=subprocess.STDOUT)
    job.update(process=process, log=log, label=label, started=time.time())
    return job_status()


# ---------- pages and info ----------

@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/info")
def info():
    env = dotenv_values(ROOT / ".env")  # only the model name and the batch size are used
    model = env.get("OPENAI_MODEL") or "gpt-4.1-mini"
    batch = int(env.get("OPENAI_BATCH_SIZE") or 20) if str(env.get("OPENAI_BATCH_SIZE") or "20").isdigit() else 20
    pdfs = sorted(p.name for p in INPUT.glob("*.pdf")) if INPUT.is_dir() else []
    return dict(pdfs=pdfs, dpis=list(DPI_CHOICES), model=model, batch=batch,
                ocr={engine: ocr_folders(engine) for engine in ENGINES})


@app.get("/api/pages/{engine}/{folder}")
def pages(engine: Literal["paddle", "glm", "qwen"], folder: str):
    source = inside(ENGINES[engine], folder)
    notes = page_notes(source)
    return [dict(page=n, text=p.read_text(encoding="utf-8", errors="replace"), note=notes.get(n))
            for n, p in page_files(source).items()]


@app.post("/api/upload")
async def upload(request: Request, name: str):
    """Save an uploaded PDF (sent as raw bytes) into input/. Never overwrites:
    a second file with the same name becomes "name 2.pdf"."""
    stem = re.sub(r"[^\w .()-]", "_", Path(name).stem).strip(" .") or "upload"
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only .pdf files can be uploaded.")
    data = await request.body()
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "This file is not a PDF.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "The PDF is larger than 300 MB.")
    INPUT.mkdir(exist_ok=True)
    target, n = INPUT / f"{stem}.pdf", 1
    while target.exists():
        n += 1
        target = INPUT / f"{stem} {n}.pdf"
    target.write_bytes(data)
    return dict(name=target.name, size=len(data))


@app.get("/api/pdf/{name}")
def pdf_file(name: str):
    """The PDF itself, shown by the browser's own PDF viewer."""
    path = inside(INPUT, name)
    return FileResponse(path, media_type="application/pdf",
                        headers={"Content-Disposition": "inline"})


@app.get("/api/pdf/{name}/page/{number}")
def pdf_page(name: str, number: int):
    """One page of the PDF as a JPEG image, for side-by-side checking with the OCR."""
    with pymupdf.open(inside(INPUT, name)) as pdf:
        if not 1 <= number <= pdf.page_count:
            raise HTTPException(404, f"The PDF has no page {number}.")
        image = pdf[number - 1].get_pixmap(dpi=110, alpha=False).tobytes("jpeg", jpg_quality=80)
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


# ---------- runs ----------

class OcrRun(BaseModel):
    engine: Literal["paddle", "glm", "qwen"]
    pdf: str
    pages: str = ""  # empty = all pages, or e.g. "1-10" or "6,18,20"
    dpi: int = 240


class OpenAIRun(BaseModel):
    engine: Literal["paddle", "glm", "qwen"]
    folder: str
    pages: list[int]
    allow_upload: bool = False


@app.post("/api/ocr")
def run_ocr(req: OcrRun):
    pdf = inside(INPUT, req.pdf)
    if req.dpi not in DPI_CHOICES or not re.fullmatch(r"[\d,\- ]*", req.pages):
        raise HTTPException(400, "Pages must look like 1-10 or 6,18,20; DPI must be one of the choices.")
    args = {"paddle": ["main.py"], "glm": ["main.py", "--engine", "glm"],
            "qwen": ["qwen_ocr.py"]}[req.engine] + ["--input", str(pdf), "--dpi", str(req.dpi)]
    if req.pages.strip():
        args += ["--pages", req.pages.replace(" ", "")]
    return start(f"{req.engine} OCR of {pdf.name}", args)


@app.post("/api/openai")
def run_openai(req: OpenAIRun):
    if not req.allow_upload:
        raise HTTPException(400, "Nothing sent. Tick the box to allow sending these pages to OpenAI.")
    source = inside(ENGINES[req.engine], req.folder)
    files = page_files(source)
    chosen = sorted(set(req.pages))
    if not chosen or any(n not in files for n in chosen):
        raise HTTPException(400, "Choose at least one page that exists in this folder.")
    name = source.name if req.engine == "paddle" else f"{req.engine} {source.name}"
    if len(chosen) < len(files):
        # Copy only the ticked pages; file names keep the original page numbers.
        name += f" pages {chosen[0]}-{chosen[-1]}"
        source = fresh_folder(SELECTED / name)
        for n in chosen:
            shutil.copy2(files[n], source / files[n].name)
    args = ["main.py", "--stage", "openai-only", "--input-dir", str(source),
            "--output-dir", str(RESULTS / name), "--allow-openai-upload", "--free-usage-confirmed"]
    return start(f"OpenAI on {len(chosen)} pages of {req.folder}", args)


@app.get("/api/job")
def job_status():
    if not job:
        return dict(state="idle")
    code = job["process"].poll()
    state = "running" if code is None else "done" if code == 0 else "failed"
    log = job["log"].read_text(encoding="utf-8", errors="replace")
    return dict(state=state, label=job["label"], seconds=round(time.time() - job["started"]),
                log=log[-8000:])


@app.post("/api/job/stop")
def stop_job():
    if job and job["process"].poll() is None:
        job["process"].terminate()
    return job_status()


# ---------- results ----------

@app.get("/api/results")
def results():
    runs = [d for d in RESULTS.iterdir() if (d / "final_output.json").exists()] if RESULTS.is_dir() else []
    runs.sort(key=lambda d: (d / "final_output.json").stat().st_mtime, reverse=True)
    listed = []
    for d in runs:
        final = read_json(d / "final_output.json")
        listed.append(dict(name=d.name, model=final.get("model"), deeds=final.get("total_deeds")))
    return listed


@app.get("/api/results/{name}")
def result(name: str):
    folder = inside(RESULTS, name)
    return dict(final=read_json(folder / "final_output.json"), conflicts=read_json(folder / "conflicts.json"))


PORT = 8000

if __name__ == "__main__":
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            raise SystemExit(
                f"Port {PORT} is already in use, probably by an older copy of this viewer.\n"
                "Close that terminal, or stop it in PowerShell with:\n"
                f"  Get-NetTCPConnection -LocalPort {PORT} -State Listen | "
                "ForEach-Object { Stop-Process -Id $_.OwningProcess }\n"
                "Then run python web_app.py again.")
    print(f"Sale deed viewer: open http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=PORT)
