# Sale Deed Extraction: scanned PDF → structured JSON → PostgreSQL / GIS

Turns scanned Indian sale deed PDFs into one structured record per deed:
seller, buyer, land area, khasra numbers, price, date, circle rate and more.
A single PDF can contain several deeds; the pipeline finds where each one
starts and ends.

- **OCR runs locally** on your own GPU (Ollama). Scans never leave the computer at this step.
- **OpenAI** reads the OCR text, splits it into deeds and fills the fields.
- **Python checks** every value against the OCR text of the deed's own pages
  and lists anything suspicious in a "please check" report.
- **PostgreSQL + PostGIS** stores the results, ready to join to a khasra map.
- **A local web viewer** lets you upload a PDF, run every step and read the results.

For how the code works inside, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Contents

1. [How it works](#how-it-works)
2. [What it extracts](#what-it-extracts)
3. [Requirements](#requirements)
4. [Setup](#setup)
5. [How to run](#how-to-run)
6. [Output files](#output-files)
7. [Project layout](#project-layout)
8. [Configuration (.env)](#configuration-env)
9. [Accuracy, cost and limits](#accuracy-cost-and-limits)
10. [Privacy](#privacy)
11. [Maintainer notes and change history](#maintainer-notes)

---

## How it works

```text
 PDF in input/
    │
    ▼
 STAGE 1 · OCR  (local GPU via Ollama, free)        python main.py [--engine glm]
    PDF page → image (240 DPI) → OCR model → loop/cut-off check → retry
    (higher contrast, then page split in two) → page_001.txt, page_002.txt …
    Models: PaddleOCR-VL 1.5 (default) · GLM-OCR 0.9B (--engine glm) · Qwen3-VL 2B (qwen_ocr.py)
    │
    ▼
 STAGE 2 · OPENAI  (cloud, paid, needs explicit flags)   python main.py --stage openai-only
    Rolling batches: 20 new pages + 3 overlap pages + a short summary of the
    previous answer → one request → for every page SAME_DEED / NEW_DEED /
    UNCERTAIN, and for each open or new deed its checklist and fields.
    Python merges the batches, then validates each deed on its own pages only:
    amounts (digits and words, 10×/100× slips), khasra, certificate variants,
    registration numbers.
    → final_output.json   (NEW SALE DEED 1, 2, …)
    → conflicts.json      (values to check, with page numbers)
    │
    ▼
 STAGE 3 · GIS  (local, free)                       python main.py --stage gis [--load-db]
    Normalises the fields (khasra split, area in sq m, village key)
    → gis_output.json, gis_output.geojson
    → PostgreSQL tables: sale_deeds (one row per deed), conflicts (one row per value)

 WEB VIEWER  python web_app.py → http://127.0.0.1:8000  (runs stages 1 and 2 from the browser)
```

Each stage reads the files of the previous one, so you can rerun any stage
without repeating the others.

---

## What it extracts

One record per sale deed:

| Field | Meaning |
|---|---|
| `seller_name`, `buyer_name` | Each party once, with its signing representative (`{"name", "represented_by"}`) |
| `bigha`, `biswa` | Area sold, in traditional units |
| `khasra_number` | Survey numbers as printed, e.g. `26//7/1 min (2-08)` |
| `selling_price`, `consideration_amount` | Amounts in rupees |
| `sale_deed_date` | Execution date (YYYY-MM-DD) |
| `circle_rate_per_area` | Government rate: `amount` and `unit` |
| `circle_rate_amount` | Total government (minimum) value |
| `buyer_address`, `village`, `property_address`, `intended_land_use` | Location and use |

Plus, per deed: page range, stamp certificate numbers, registration numbers,
why the model thinks a new deed starts, conflicts and doubts.

**Supported deed types.** Built and tested for **agricultural land**
(bigha/biswa/khasra). Residential deeds (flats, houses) work, but the
area in sq m is not captured yet. Industrial deeds have not been tested.
Agreements to Sell, GPAs and leases are not recognised as separate documents
yet and can be attached to the preceding deed.

---

## Requirements

| Need | For | Notes |
|---|---|---|
| Windows 10/11 | everything | Commands below are PowerShell. Other systems work with path changes |
| Python 3.12 | everything | |
| [Ollama](https://ollama.com/download) + NVIDIA GPU | Stage 1 (OCR) | Tested on a 4 GB RTX 3050. Runs on CPU too, but very slowly |
| OpenAI API key | Stage 2 | A model with Structured Outputs (Responses API) |
| PostgreSQL + PostGIS | Stage 3 `--load-db` only | Tested with PostgreSQL 18 and PostGIS 3.6 |
| LangSmith key | optional | Request tracing (time, tokens, cost) |

---

## Setup

```powershell
# 1. Get the code
git clone https://github.com/amitsinghflo123/SALEDEED-sha1.git
cd SALEDEED-sha1

# 2. Python environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. OCR models (download only the ones you will use)
ollama pull hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF   # default engine
ollama pull glm-ocr:q8_0                               # --engine glm (recommended)
ollama pull qwen3-vl:2b-instruct                       # qwen_ocr.py
ollama list

# 4. Settings: copy the template and fill in your keys
copy .env.example .env
notepad .env

# 5. Folders for your files (both are git-ignored)
mkdir input, output
```

If PowerShell blocks `Activate.ps1`, run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first,
or call `.\.venv\Scripts\python.exe` directly instead of `python`.

Check that everything is installed:

```powershell
python -m unittest discover -s tests     # offline, no API calls
```

---

## How to run

Put your PDF in `input\`. All commands run from the project folder with the
virtual environment active. The examples use `input\my deed.pdf`.

### Option A: web viewer (easiest)

```powershell
python web_app.py
```

Open **http://127.0.0.1:8000**. Then:

1. **OCR tab:** upload a PDF, choose the model (PaddleOCR-VL, GLM-OCR or Qwen3-VL) and start OCR.
   Each page's text is shown next to the scanned page; pages to check have a badge.
2. **Send tab:** tick pages (or all), tick the upload box and send them to OpenAI.
3. **Results tab:** one card per sale deed: seller → buyer, land, price,
   government value and a "Please check" list.

It listens on 127.0.0.1 only, runs one job at a time and remembers your view on refresh.
Stop it with Ctrl+C. If port 8000 is busy:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }
```

### Option B: terminal, full pipeline (3 commands)

```powershell
# 1. OCR (local)
python main.py --engine glm --input "input\my deed.pdf"

# 2. Deeds and fields (OpenAI, paid)
python main.py --stage openai-only --input-dir "output\glm_ocr\my deed" --allow-openai-upload --free-usage-confirmed

# 3. GIS files + PostgreSQL
python main.py --stage gis --load-db --input-dir "output\openai_only\my deed"
```

A repeated run never overwrites: it writes to `my deed.2`, `my deed.3` and so
on. The console prints the folder it used; pass that folder to the next step.

### Stage 1 options: OCR

```powershell
# PaddleOCR-VL (default engine)         → output\my deed\
python main.py --input "input\my deed.pdf"
python main.py "input\my deed.pdf"                       # same, shorter

# GLM-OCR (recommended: faster, fewer failed pages) → output\glm_ocr\my deed\
python main.py --engine glm --input "input\my deed.pdf"
python main.py --engine glm --input "input\my deed.pdf" --fast         # skip the zoomed second reading
python main.py --engine glm --input "input\my deed.pdf" --task table   # tables only

# Qwen3-VL 2B                           → output\qwen_ocr\my deed\
python qwen_ocr.py --input "input\my deed.pdf"

# Any engine: some pages or a lower resolution (120, 144, 180, 240 DPI; default 240)
python main.py --engine glm --input "input\my deed.pdf" --pages 1-10
python main.py --engine glm --input "input\my deed.pdf" --pages 6,18,20 --dpi 180
```

With no `--input`, the default PDF is `input\SALE DEED.pdf`.
Pages that still fail after retries are marked `[UNRELIABLE OCR …]` or
`[No text recognized]`; GLM also writes `review.txt` with numbers to check.

Typical speed on a 4 GB GPU: GLM ≈ 13 s/page, PaddleOCR-VL ≈ 25 s/page,
Qwen3-VL ≈ 56 s/page.

### Stage 2 options: OpenAI

```powershell
# Normal run on an OCR folder → output\openai_only\<folder name>\
python main.py --stage openai-only --input-dir "output\glm_ocr\my deed" --allow-openai-upload --free-usage-confirmed

# Choose the result folder yourself
python main.py --stage openai-only --input-dir "output\glm_ocr\my deed" --output-dir "output\openai_only\test 1" --allow-openai-upload --free-usage-confirmed

# Continue a run stopped by an error (saved batches are reused, only missing ones are sent)
python main.py --stage openai-only --input-dir "output\glm_ocr\my deed" --resume "output\openai_only\my deed" --allow-openai-upload --free-usage-confirmed
```

The two flags are required on purpose: they confirm that you allow the deed
text to be sent to OpenAI and that you accept the cost. Model, reasoning
effort, batch size and overlap come from `.env` (see below).

### Stage 3 options: GIS and PostgreSQL

```powershell
# GIS files only (no database)
python main.py --stage gis --input-dir "output\openai_only\my deed"

# GIS files + load into PostgreSQL (database is created if missing)
python main.py --stage gis --load-db --input-dir "output\openai_only\my deed"
```

Loading the same PDF again replaces its rows; it never adds copies.
Then, in pgAdmin or `psql`:

```sql
SELECT * FROM sale_deeds ORDER BY source_document, deed_number;
SELECT * FROM conflicts  WHERE found_by = 'model';     -- skip Python's khasra flags
SELECT source_document, deed_number, village, selling_price, review_status, conflict_count
FROM sale_deeds WHERE review_status = 'needs_review';
```

| Table | One row per | Main columns |
|---|---|---|
| `sale_deeds` | sale deed | all fields above (names and khasra as text arrays), pages, state, tehsil, area_sqm, registration and certificate numbers, parcels (jsonb), review status, doubts, `geom` (empty until a khasra map is joined) |
| `conflicts` | conflicting value | deed, field, value, page, used value, reason, found_by (`model` or `python`) |
| `spatial_ref_sys` | — | created by PostGIS itself |

### Tests

```powershell
python -m unittest discover -s tests
```

Offline, with fictional data and a fake model: they check the code paths,
not real extraction accuracy.

---

## Output files

```text
output\
├── glm_ocr\my deed\                 Stage 1 (GLM); PaddleOCR writes to output\my deed\
│   ├── page_001.txt …               OCR text, one file per PDF page
│   └── review.txt                   numbers the zoomed reading saw differently
├── openai_only\my deed\             Stage 2
│   ├── batch_01.json …              raw model answer per batch (page decisions)
│   ├── final_output.json            NEW SALE DEED 1, 2, … with all fields
│   ├── conflicts.json               values to check, with pages and reasons
│   ├── gis_output.json              Stage 3: normalised records
│   └── gis_output.geojson           Stage 3: map layer (no names or addresses)
└── web_logs\                        logs of runs started from the web viewer
```

---

## Project layout

```text
main.py                  single entry point: --stage ocr | openai-only | gis
web_app.py, web/         local FastAPI viewer (index.html)
qwen_ocr.py              Qwen3-VL OCR, reuses paddle_ocr/
paddle_ocr/              Stage 1, PaddleOCR-VL
  config.py              paths, DPI, model, token limits
  prompts.py             OCR prompt
  pdf_converter.py       page selection and rendering
  ocr_engine.py          Ollama calls and streaming
  image_processing.py    contrast and page split for retries
  text_processing.py     loop detection and formatting
  pipeline.py            per-page loop, retries, saving
glm_ocr/                 Stage 1, GLM-OCR (same seven files, plus zoomed second reading)
deed_processing/         Stage 2, OpenAI
  config.py              .env settings, batch size, overlap, reasoning effort
  client.py              OpenAI requests (Structured Outputs) and LangSmith tracing
  pages.py               reading page files, batch windows, safe saving
  prompts.py             the instructions sent to the model
  schemas.py             Pydantic answer schema
  context.py             what each batch carries forward
  merger.py              joining deeds across batches
  validation.py          Python checks on each deed's own pages
  reports.py             final ranges, final_output.json, conflicts.json
  pipeline.py            batch loop and resume
gis_export/              Stage 3
  normalize.py           khasra split, units to sq m, village key, GeoJSON
  database.py            PostgreSQL schema and loading
  export.py              writes the GIS files, optionally loads the database
tests/                   offline tests (fictional data)
.env.example             settings template
ARCHITECTURE.md          code walkthrough
```

---

## Configuration (.env)

Copy `.env.example` to `.env`. Never commit `.env`.

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | — | Required for Stage 2 |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Any model with Structured Outputs |
| `OPENAI_REASONING_EFFORT` | model default | `low`, `medium`, `high` for reasoning models. `low` was fastest with the same accuracy in tests |
| `OPENAI_BATCH_SIZE` | `20` | New pages per request |
| `OPENAI_OVERLAP` | `3` | Pages of the previous batch shown again |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT` | off | Optional tracing |
| `LANGSMITH_HIDE_INPUTS`, `LANGSMITH_HIDE_OUTPUTS` | — | Set to `true` to keep deed text out of LangSmith |
| `DATABASE_URL` | — | `postgresql://<user>:<password>@localhost:5432/sale_deeds`, for `--load-db` |

---

## Accuracy, cost and limits

Measured on three private test PDFs (78, 58 and 114 pages, 15 deeds), checked by hand against the OCR text:

- Deed boundaries correct for all deeds that are real sale deeds; one PDF had
  two Agreements to Sell attached to the deed before them (known limit).
- Stage 2 takes about 50–90 s per PDF and costs about ₹1–2 with
  `gpt-6-luna` at low reasoning effort (prompt caching on).
- The Python amount check caught and corrected a 10× price slip the model made.

Known limits:

- OCR can misread handwriting and faint numbers; always check `conflicts.json` and `review.txt` against the scan.
- No field yet for urban or industrial area (sq m, plot number, built-up area).
- Area in sq m is converted only for Delhi (1 acre = 4.8 bigha = 96 biswa).
- Tehsil only when printed in the property address; district is not extracted.
- `geom` stays empty until a cadastral (khasra) map is loaded and joined.
- The Python khasra check also flags khasra numbers from addresses and ownership history (false positives).

---

## Privacy

- `input/`, `output/` and `.env` are git-ignored. Do not commit deeds, OCR text or results.
- Stage 1 and Stage 3 run fully on your computer.
- Stage 2 sends the OCR text to OpenAI (`store=False`). LangSmith, when enabled,
  also receives it unless `LANGSMITH_HIDE_INPUTS/OUTPUTS=true`.
- The GeoJSON map layer leaves out names and addresses.
- Tests use fictional data only.

---

<a id="maintainer-notes"></a>
## Maintainer notes and change history

Kept for the project owner and future maintainers. See [AGENTS.md](AGENTS.md).

### Working rules

- Keep scans and results local by default. Never include deed contents or
  secrets in project documentation. Avoid unnecessary model downloads.
- Ask and wait for explicit permission before uploading files or consuming
  cloud GPU resources, including notebook pushes, reruns and retries. Identify
  files, destination, hardware and runtime limit.
- Never use paid resources without confirming the cost first. For approved
  cloud GPU experiments prefer private Kaggle T4 x 2 notebooks, internet off by
  default, bounded runtime and verified shutdown.
- Keep one entry point (`main.py`) and a small set of modules. Update this
  README with every change: dated entry below, decisions, checks, open issues.

### Open issues and next steps

- Installed Ollama 0.40.26 on the owner's PC lost its CUDA files in an
  interrupted update (CPU-only). Reinstall from ollama.com/download.
- Proposed, not built: `OTHER_DOCUMENT` page relationship (Agreement to Sell,
  GPA, lease), circle-rate unit rule, khasra check that ignores addresses and
  ownership history, fields for urban/industrial area and plot number.
- GIS: join `sale_deeds` to a cadastral (khasra) map to fill `geom`.

### Historical PaddleOCR evidence (first 78-page PDF)

Both 240 DPI runs below predate the modular refactor. Counts come from
`output/SALE DEED.pdf.240dpi.timings.csv` and the corresponding
`.2.timings.csv`. They measure completion status, not transcription accuracy.

| Saved run | Pages | Normal | Enhanced | Split | Partial | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 78 | 71 | 1 | 2 | 4 | 0 |
| Second | 78 | 72 | 1 | 2 | 3 | 0 |

For the second run, see `output/SALE DEED.pdf.240dpi.2.review.txt`.
Check the joins on pages 1 and 4 and the enhanced reading on page 55 in
addition to the three partial pages. A normal completion can still contain
wrong names, amounts or identifiers.

**Verified during refactoring.** Reformatting both saved raw transcripts
reproduced their formatted text exactly. Simulated responses exercised normal,
enhanced, split, partial and failed outcomes. A synthetic one-page PDF passed
through the actual local model. These were one-off OCR checks.

**Page output verification.** Replaying the second saved run in a temporary
directory produced 78 matching page files and a byte-identical combined
transcript. Simulated interruption and rerun checks verified that earlier
files survive and selected pages retain their original numbers.

**Suggested next check.** If improving recognition, compare pages 6, 18 and 20
against their scans and saved readings at the same DPI. Use pages 1, 4 and 55
to check for regressions. Record which errors changed before deciding whether
to rerun all pages. No OCR accuracy benchmark has been established.

### Change history

- 2026-12-29 - README rewritten for GitHub readers: what it does, pipeline
  diagram, extracted fields, requirements, setup, every way to run (web
  viewer, three-command pipeline, all OCR/OpenAI/GIS options, tests),
  outputs, layout, .env table, accuracy and privacy. Maintainer rules,
  evidence and this history moved to the end. ARCHITECTURE.md updated to
  the three stages (GLM engine, PostgreSQL two-table layout).
- 2026-12-29 - Prepared for GitHub: added `.env.example` (setting names only,
  no values; LangSmith inputs and outputs hidden by default) and replaced the
  real village name in the GIS tests with a fictional one. Checked: no API
  keys, database passwords, certificate numbers or party names in the files
  to be pushed; `input/`, `output/` and `.env` stay ignored; 38 tests pass.
- 2026-12-28 - Tested read-only pgAdmin preview files in a private result
  folder. These are one-time snapshots, not automatic exports. The current
  loader keys records by deed ID across runs, so loading another OCR version
  can replace existing deeds and conflicts. Use a preview for comparison
  until separate run identifiers are supported.

- 2026-12-28 - Database reduced to two tables (owner's request). `--load-db`
  now drops the earlier `deeds`, `parties`, `parcels` and writes
  `sale_deeds` (one row per deed: the 14 fields as columns, names and khasra
  as text arrays, representatives in parallel arrays, circle-rate unit as
  printed, plus state, tehsil, area_sqm, registrations, certificates,
  `parcels` jsonb, review status, conflict count, doubts and an empty
  `geom`) and `conflicts` (one row per conflicting value from
  `conflicts.json`: field, value, page, used value, reason, found_by).
  Reloading a PDF replaces its rows and removes deeds that no longer exist.
  `spatial_ref_sys` stays: it is PostGIS's own table, needed for `geom`.
  Checked: 38 offline tests; loaded SALE DEED.32, sale deed 58.7 and glm
  sale deed 76-189 into the local database (15 deeds, 58 conflict rows).
- 2026-12-28 - GIS export, new package [gis_export/](gis_export/) (owner's
  choice: PostgreSQL + PostGIS, psycopg driver, connection in `.env`
  `DATABASE_URL`, geometry empty until a khasra map exists).
  `python main.py --stage gis --input-dir "output\openai_only\<run>"` writes
  `gis_output.json` (one record per deed: deed_id = first stamp
  certificate, location state/tehsil/village + `village_key`, parties,
  parcels split from the khasra strings with `khasra_key`, `partial` for
  min, bigha-biswa per parcel, areas in sq m, money, review status) and
  `gis_output.geojson` (one Feature per deed, geometry null, no names or
  addresses). `--load-db` also creates the database if missing, the
  PostGIS extension and tables (now `sale_deeds` and `conflicts`, see the
  entry above) and upserts by deed_id, keeping joined geometry. No LLM and no network except the local database. Rules: Delhi
  only has an area conversion (1 acre = 4.8 bigha = 96 biswa, as the deeds
  compute circle values); other states give area_sqm null until an official
  rule is added in `STATE_UNITS`. Khasra in parentheses is read as
  bigha-biswa; `12 & 13 (2-00)` gives two parcels sharing one area (area left
  null, `shared_with`). A rate unit with its own count (`per 96 Biswas`)
  is not normalised: unit null, printed unit kept. Known limits: tehsil only when printed in the
  property address; district is not extracted; a killa written alone after
  its rectangle (`26/9, 10 min`) stays `10`. Checked: export of
  glm sale deed 76-189, SALE DEED.32 and sale deed 58.7 (15 deeds); 37
  offline tests. Database load not yet run: DATABASE_URL is not in .env.
- 2026-12-28 - Moved the root `run_openai.py` workflow into
  [deed_processing](deed_processing/). Settings, request context, merging,
  validation and reporting have separate modules. See the
  [module map](ARCHITECTURE.md#3-build-the-openai-request).
  CLI and web entry points remain unchanged. Verified the prompt hash,
  mocked CLI dispatch and 35 offline tests. Replayed three local runs with
  tracing disabled. The original report steps and refactored code produced
  identical JSON. Two older archived runs differ from both versions in survey
  data or conflict handling. Compare historical results against their original
  software version before using them as regression baselines. No live calls.

- 2026-12-27 - Python amount check (`check_amounts` in `reports.py`). Each
  of selling_price, consideration_amount and circle_rate_amount must be
  printed on the deed's own pages, in digits (Indian or international
  format) or in English words. A value 10 or 100 times off whose corrected
  value is printed is corrected, with a doubt; any other unprinted value
  becomes a Python conflict. Reason: on the 114-page PDF the model wrote
  `66,00,000` as 66000000 for deed 2, with no warning. Replayed from saved
  batches (no OpenAI call): that deed is corrected to 6600000; the other 15
  deeds of SALE DEED.32 and sale deed 58.7 are unchanged and not flagged.
  The saved result `glm sale deed 76-189` was rebuilt with the check.
- 2026-12-27 - `qwen_ocr.py`: empty pages fixed. In the Qwen run of sale deed
  58 (`output/qwen_ocr/sale deed 58.4`) Ollama ran out of memory
  (`std::bad_alloc`) after page 26, so pages 27-41 failed in about 1 s each
  and were saved as `[No text recognized]` (same in `58.3`, pages 6-18).
  Like GLM-OCR, the model is now reloaded every 4 readings and once more
  after an error; after 3 failed readings in a row the run stops instead of
  saving empty pages. Check: pages 33-34 read fully on the GPU (page 34, the
  registration page, 1873 characters). Qwen 2B still loops on many pages (11
  of 42 marked unreliable); GLM-OCR had no empty or unreliable page on sale
  deed 58 or the 114-page PDF.
- 2026-12-27 - GLM-OCR second reading no longer writes text twice (owner's
  request: repeated text confuses the LLM). `use_second_numbers`
  (`glm_ocr/text_processing.py`) puts the zoomed reading's land number in
  place of the first one, so the page text holds it once. It changes only the
  number, and only when the words around it match exactly one place on the
  page, the old number is nowhere in the zoomed reading, no part of the number
  was lost, and it is not an amount after Rs. or a date. Otherwise the text
  stays as first read. Every difference (old and new number) goes to
  `review.txt` in the page folder, written while the run is going, and the
  viewer shows it above the page text with the "check" badge; it is not sent
  to OpenAI. Trade-off: the LLM sees only the zoomed number, which can also be
  wrong, so check `review.txt` against the scan. Known limit: single-digit
  numbers (8 against 3 Biswa) are not compared. The contrast and
  two-half retries already wrote one text only and are unchanged. GLM folders
  made earlier still hold `[SECOND READING` blocks, so the prompt rule stays.
  Checks: offline tests; SALE DEED page 3 read live (`26/7/4` became
  `26/7/1`, once in the text); page 28 replayed from saved text (`2,001`
  became `2.00`); placement tried on all 155 saved pages with Paddle's text as
  a stand-in second reading: every change landed on the right number. Not yet
  run live on a whole PDF, because of the next point. Later the same day:
  a new 114-page PDF, read with Ollama's official portable copy (same
  version, GPU files present): 1496 s, 12.7 s median, all pages `stop`, 3
  pages noted in `review.txt`, none changed (a number written twice on a
  page, a PIN code, and an amount the first reading got wrong, `36,000,000`
  for `36,00,000`: amounts are never replaced, so check the note).
- 2026-12-27 - **Open: Ollama runs on the CPU only.** Its update to 0.40.26 on
  2026-12-26 stopped half way (`lib/ollama/cuda_v13` is missing, an `is-*.tmp`
  file is left in `cuda_v12`), so it finds no GPU and one page takes minutes
  instead of about 8 s. Reinstall Ollama (models are kept), then check that
  `ollama ps` shows GPU during a run before starting OCR.
- 2026-12-26 - `prompts.py` rewritten shorter and simpler (20,905 -> about
  18,700 characters): same rules, duplicates removed, stale "ten new pages"
  fixed, rule table as a list, khasra synonyms added (sy. no., gat, killa or
  mustatil, CTS), "circle-rate value vs. consideration" named as not a
  conflict. A first version dropped "never merge disagreeing values" and a
  live run put a declaration's khasra into the field; the rule is back.
  New Python steps `other_amounts` and `drop_conflict_khasras` (above).
  Live check (gpt-6-luna low, 20-page batches, Paddle OCR folders):
  SALE DEED.32 has the same 15 fields for all 6 deeds as run 28; sale deed
  58.7 has the same deed ranges, registration numbers and amounts as 58.3,
  with deed 5's typo khasra now removed by Python. Output size and time did
  not change (about 50-55 s): time comes from the output length, not the
  prompt length. Still varies run to run: optional conflicts (e.g. deed 5's
  "Rs.30,000/-" page, deed 1's map unit) are found in some runs only.
  Several runs stopped on network errors and were resumed with `--resume`.
- 2026-12-25 - GLM-OCR second, zoomed reading (`glm_ocr/config.py`
  `SECOND_READ`, on by default; `main.py --engine glm --fast` skips it). A
  page that mentions land numbers (khasra, bigha, biswa, survey, plot, area
  units, circle rate, Hindi equivalents) is read again in two halves; lines
  about land numbers whose numbers the first reading lacks are added under
  `[SECOND READING ...]`, marked "check" in the viewer and reported as a
  conflict by the OpenAI prompt. Other differing lines (dates, addresses,
  amounts) were dropped after a first full run: they added noise, and one
  half-reading misread an amount. SALE DEED, all 78 pages: 651 s (452 s
  without, +44%); flagged pages 3 (`26/7/1min` against the first reading's
  `26/7/4min`, scan `26//7/1min`) and 28 (`2.00 Bigha` against `2,001
  Bigha`), both real misreads of the first reading; no false flags.
- 2026-12-25 - Web viewer keeps its view after a browser refresh (tab, OCR
  model and folder, open page, ticked pages, result run and deed, PDF viewer
  open). Checked in headless Edge: chose GLM / sale deed 58 / page 17, ticked
  pages 1-10, opened result deed 3, reloaded: all restored, no script errors.
- 2026-12-25 - GLM-OCR is now its own package `glm_ocr/` (owner asked for
  the same module split as paddle_ocr: config, prompts, pdf_converter,
  image_processing, ocr_engine, text_processing, pipeline), started with
  `python main.py --engine glm` (one entry point); the single-file
  `glm_ocr.py` was removed. Its pages are no longer passed through
  paddle_ocr's label re-pairing, so the only change from the earlier output is
  that `label : value` rows are no longer column-aligned. Check: pages 1-14
  and 65 of SALE DEED gave the same text (4.7 s median, two model reloads, no
  errors); `--task table` on sale deed 58 page 17; offline tests pass.
- 2026-12-25 - Added `glm_ocr.py` (GLM-OCR 0.9B, `glm-ocr:q8_0`, local
  Ollama, 240 DPI), a separate file like `qwen_ocr.py` that reuses
  paddle_ocr's rendering, retries, loop detection and saving and writes to
  `output/glm_ocr/`. GLM-OCR only follows its fixed task prompts:
  `Text Recognition:` (default, whole page) or `Table Recognition:`
  (`--task table`, tables only); a written prompt is not used. Ollama's GLM
  runner kept about 0.15 GB more memory per image and ran out after 8 pages
  on this 8 GB PC, so the model is reloaded every 6 readings and once after an
  error. Web viewer lists it as "GLM-OCR 0.9B". Full SALE DEED run: 78 pages,
  4.8 s median, 452 s total; 75 normal, 2 partial (20, 24: invented text,
  marked), 1 failed (62, a stamp-only page). Compared with PaddleOCR: the
  side-by-side boxes come out as `label : value` rows, including page 65's
  "Circle Rate Amount : Rs. 81,15,625/-" that PaddleOCR split; pages 6, 18 and
  30 gave short real stamp text instead of invented text; all amounts and the
  page 39 certificate variant match. Misreads: page 3 khasra `26/7/4min`
  (scan `26//7/1min`, under a signature; PaddleOCR `26//7/min`) and page 66's
  half-cut top line (date and serial number) skipped. That line reads
  12/10/2018 on the scan, so PaddleOCR's "2010" there was an OCR misread, not a
  deed error. No OpenAI run on GLM output yet.
- 2026-12-25 - Two Python checks, format-neutral: (1) certificate variants -
  a number on a deed's own pages one or two characters away from that deed's
  certificate (Levenshtein, spaces/dashes ignored, other deeds' numbers and
  model-reported pages skipped) is listed; (2) registration numbers lose
  thousands commas ("7,825" -> "7825") and repeats. sale deed 58 run 58.3
  (gpt-6-luna low, 20-page batches): 50 s, $0.0106; 5 of the 6 earlier gpt-4.1
  errors fixed (circle values deeds 1, 2, 5; Palace Apartment; Dhamdah);
  the deed 5 certificate variant on page 74 is now found by the new check.
- 2026-12-25 - identity_test is short ("continues deed N") on plain continuation
  pages (not a stamp front, no execution clause, no new certificate or
  registration number) and a full sentence otherwise and always for NEW_DEED
  or UNCERTAIN. Run 28 (20-page batches): 72/72 checked fields correct (first
  run with deed 6 circle value 81,15,625), all 6 deeds, 5 real conflicts;
  identity_test text 10.7K -> 4.5K chars, output 43K -> 37K chars; 54 s,
  $0.0101 (run 27: 83 s). Output tokens were about equal (13.0K vs 12.7K,
  reasoning tokens vary), so part of the time gain may be server speed.
- 2026-12-22 - Conflict filter reads amounts in words (English and Hindi number
  words, lakh/crore/thousand/hundred, Devanagari digits, common misspellings
  such as "Fourty"; paise ignored) before comparing; an unknown word leaves
  the value as before. Only values the model lists in its conflicts are
  checked. Run 27 (20-page batches): 83 s, $0.0099, 71/72 checked fields
  correct (deed 6 circle value null); 4 real conflicts incl. the Python
  khasra flag on page 47; the deed 2 amount-in-words error on page 17 is now
  kept instead of ignored.
- 2026-12-22 - Python khasra check in conflicts.json (found_by "python"): each
  deed's own pages only are scanned for a khasra/survey label (English, Hindi);
  a page printing a different number than the deed's khasra_number is listed.
  Skipped: ownership history, addresses (R/o, S/o), boundaries, areas, pages the
  model already reported. Format ("26//7" = "26/7", "min", printed areas) is
  ignored. The same khasra in two deeds is never a conflict. Replays: run 26
  page 47 and run 23 page 11 now found; sale deed 58 deed 5 page 62 (550 vs
  558) found; no false flags on 7 saved runs. Final conflict counts now include
  Python flags. Run 26 (20-page batches): 84 s, $0.0098, main fields as run 25.
- 2026-12-22 - Batches now default to 20 new pages + 3 overlap pages (4 requests
  for 78 pages instead of 8); `OPENAI_BATCH_SIZE` / `OPENAI_OVERLAP` in `.env`
  override (10 and 2 restore the previous setup). The open deed in full and the
  earlier-deed summaries still go to every batch. Resume keeps the batch size of
  the run's batch_01.json. Run 25 (10 pages, 169 s) was slow only because OpenAI
  answered ~40% slower per batch with the same tokens. 20-page accuracy is not
  yet checked live; 12 offline tests pass.
- 2026-12-22 - Run 23 (new per-batch deeds, gpt-6-luna low) on SALE DEED:
  111 s, $0.012 (run 22: 135 s, $0.024); all 6 deeds, registration numbers,
  parties, amounts and circle values correct; 2 conflicts, no false ones
  (run 22: 35). Two gaps, fixed in the prompt in a format-neutral way: deeds
  5-6 lost the area printed with each khasra (FIELDS: keep each survey
  number's printed area in its string, any unit or form), and the page-11
  declaration khasra was not reported (CONFLICTS: compare every page that
  restates the property, whatever its name or language; SELF_CHECK (k)).
  Offline tests pass; not yet run live.
- 2026-12-21 - Faster batches, same output files. Each batch now returns only
  the deeds with a page in it (the open deed, updated, and new deeds);
  `previous_result` carries the open deed in full, one line per earlier deed
  (number, pages, certificate, registration) and `next_deed_number`.
  `run_openai.merge_deeds` replaces `keep_dropped`: earlier deeds are kept
  unchanged (a repeated closed deed is ignored), a forgotten open deed is
  kept, deeds starting after the pages already read are new whatever their
  number, and all deeds are renumbered in page order. Conflicts: a stricter
  prompt rule plus `reports.real_conflicts`, which moves to
  `conflicts.json` "ignored" any entry with one value, the same value in
  another format ("2 Bighas" = "2.00 Bigha", "Rs. 3.850.000.00" = 38,50,000)
  or a value not printed on the page it names; the value used counts as one
  value. Offline checks: 10 tests pass; replaying run 22's saved batches
  through the merge gives the same 6 deeds; the filter keeps 4 of run 22's
  35 conflicts (all real) and 5 of run 20's 6. `previous_result` is 71%
  smaller over 8 batches. Not yet run live.
- 2026-12-21 - Optional `OPENAI_REASONING_EFFORT` in `.env` (none, minimal,
  low, medium, high, xhigh, max; empty = the model's default). Sent as
  `reasoning.effort` on every request; only reasoning models (GPT-5/GPT-6)
  accept it. The start message and `final_output.json` "model" now read e.g.
  `gpt-6-luna (reasoning low)`. Purpose: shorter runs with gpt-6-luna (a full
  SALE DEED run at default medium took about 4 min, $0.028). Not yet compared
  live; offline tests pass.
- 2026-12-21 - Added the local web viewer (`web_app.py`, `web/index.html`;
  `fastapi`, `uvicorn` in requirements). Checked locally: every endpoint,
  refusal without the upload box, refusal of folder names outside `output/`,
  the background run with a harmless command, and the page in headless Edge
  (folders, 78-page picker, 6 deed cards for a saved run). No OCR or OpenAI
  run was started from it yet. Also fixed `write_report`: the last deed now
  ends at the highest page sent (`last_page`), not at the page count, so a
  partial selection such as pages 30-44 gets correct end pages.
- 2026-12-21 - Added `--resume <result folder>` to `--stage openai-only`.
  It reloads the saved `batch_NN.json` files in order, checks each matches the
  pages of its batch in the given `--input-dir`, rebuilds the carried answer
  and sends only the missing batches into the same folder. Added for runs
  stopped by an API error (e.g. exhausted credit). Two offline resume tests;
  6 tests pass. Checked that the interrupted run's 7 saved batches load.
- 2026-12-21 - Optional LangSmith tracing: `client.py` wraps the OpenAI client
  with `wrap_openai`; `run_fresh` is one `sale_deed_run` trace with one step
  per batch. Off unless `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` are
  in `.env`. Tracing sends prompts and answers (deed text) to LangSmith;
  set `LANGSMITH_HIDE_INPUTS=true` and `LANGSMITH_HIDE_OUTPUTS=true` to keep
  only timing, tokens and errors. Added `langsmith` to requirements. Offline
  tests pass. Fix the same day: `.env` is now loaded when `client.py` is
  imported, because LangSmith caches its settings on the first traced call.
  Accounts on the `aws.smith.langchain.com` site need
  `LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com`; the default
  endpoint returns 403.
- 2026-12-21 - circle_rate_amount is now defined as the printed total minimum
  value (land + construction), not one part; added self-check (j). Found on
  sale deed 58, where deeds 1 and 5 returned the land part only. Prompt text
  only; offline tests pass; no live request was made.
- 2026-12-20 - Added `qwen_ocr.py` (owner asked for a separate file) to compare
  Qwen3-VL 2B (`qwen3-vl:2b-instruct`, local Ollama, 180 DPI, 16k context)
  with PaddleOCR-VL. It reuses paddle_ocr's rendering, retries and formatting
  with a written layout prompt, and writes to `output/qwen_ocr/`. Command:
  `python qwen_ocr.py --input "input\<pdf>" --pages 1-3`. First check on
  pages 1-3 of the second PDF (RTX 3050, 4 GB): Qwen kept both e-stamp tables
  as label : value rows (PaddleOCR lost the second one) but misread one
  printed reference character that PaddleOCR read correctly; both misread one
  name. A normal text page took about 25 s with Qwen against about 5 s with
  PaddleOCR. Page 1 handwriting made Qwen loop (marked unreliable). Not yet
  compared on the first PDF's hard pages.

- 2026-12-20 - OCR label pairing (`paddle_ocr/text_processing.py`) now also
  pairs a label list followed by its values in the same block, joins one or
  two wrapped value lines of a text label (only when exactly one pairing
  fits), and checks that amounts look like money and dates and numbers
  contain digits; otherwise the text stays as recognised. PaddleOCR-VL only
  accepts its fixed task prompts ("OCR:", "Table Recognition:" ...), so the
  OCR prompt was not changed. Checked on all saved raw transcripts: the three
  runs of the first PDF are unchanged; only page 1 of the second PDF changed
  (its e-stamp header is now aligned). Its page files were re-formatted from
  the saved raw OCR without a new OCR run.

- 2026-12-19 - Universal prompt wording (labels are examples; registration
  labels and field names in English and Hindi; areas in other units go to
  doubts; Indian digit grouping for amounts). New per-deed `conflicts` list
  (item, every value with its page, used_value, reason) written to
  `conflicts.json`, plus two report-only Python flags: several registration
  numbers in one deed, a certificate listed in two deeds. Live runs 14-16
  (owner-approved): run 14 had all six ranges, registration numbers and
  fields right except a tenfold circle rate in deeds 5-6 and no conflicts
  reported; run 15 fixed the rate but leaked khasra between deeds and listed
  cross-deed differences as conflicts; run 16 copied all of deed 5's values
  into deed 6 and started deed 6 on Form-A page 61. Conclusion: with
  gpt-4.1-mini the rolling design varies between runs; prompt fixes alone do
  not stop values leaking from the open deed into a new one. Open options:
  a stronger model, freezing closed deeds in Python, or per-deed extraction.

- 2026-12-19 - Restructured `prompts.py` into named blocks (ROLE, BATCH_INPUT,
  PAGE_EVIDENCE, NEW_DEED_RULES as a table, NEW_DEED_START, CHECKLIST, FIELDS,
  SELF_CHECK, OUTPUT). Added rule R2b (an execution clause completes a deed
  that has only its stamp front), self-checks (f) one consideration price,
  (g) selling price = own consideration, (h) merge a stamp-only deed with the
  next. Registration numbers only from the registrar's labelled entry on
  registration or cover pages; no values from pages before a deed's start.
  Live runs 11-13 (owner-approved): run 11 had all six starts but took
  title-history numbers as registration numbers and copied khasra; run 12
  fixed those but split deeds 5 and 6 at their execution clauses; run 13 had
  six correct starts, correct registration numbers and values except deed 2's
  khasra (taken from overlap page 11), an extra serial number in deed 3 and
  deed 6 starting at Form-A page 61. The fixes for run 13 are not yet tested
  live. Backup of the run 10 prompt was kept outside the project.

- 2026-12-19 - Added a source-based architecture walkthrough with a fictional
  batch transition. Documentation only. No live request or accuracy test.

- 2026-12-19 - Kept only the OpenAI-only mode. Removed `--stage joint` and
  `--resume`, `deed_processing/pipeline.py`, `transactions.py`,
  `deed_template.json`, `tests/test_joint.py`, the joint prompts
  (`BATCH_RULES`, `VERIFICATION`, `INSTRUCTIONS`), schemas (`Claim`,
  `Decision`, `Batch`) and helpers (`make_client`, `pages.batches`). The text
  sent to the model is unchanged. 4 offline tests pass; no live request.

- 2026-12-18 - Three live runs (7-9) with fixes after each; run 9 found all six
  deeds and registration numbers. Added keep_dropped, end pages from the next
  start and a prompt rule against copying the previous deed's values
  (untested live). 22 offline tests pass.

- 2026-12-18 - After run 6 merged near-identical deeds (3 of 6 found), rewrote
  ROLLING_PROMPT as a decision procedure with a per-page evidence form and a
  self-check; batch-only design unchanged. 21 offline tests pass; no live
  request was made.

- 2026-12-18 - OpenAI-only now uses rolling batches only (owner's choice): each
  batch returns page decisions, a new-deed checklist, why_new_deed and fields
  for every deed so far; the last answer is final_output.json ("NEW SALE DEED
  N"). Parties are {name, represented_by}. Removed the whole-document review,
  per-deed requests, --boundaries, validation.py and final_output.txt.
  21 offline tests pass; no live request was made.

- 2026-12-18 - Made deed-start rules format-neutral (six named start signals,
  English and Hindi examples, shared pages). The final output now explains
  every new deed (reason, signals, verified quote, end reason, boundary
  status) in final_output.json and a readable final_output.txt. 43 offline
  tests pass. Not yet tried on a live run or on other deed formats.

- 2026-12-18 - Added rolling boundary detection (owner's design) as the default
  for the OpenAI-only run: 10-page batches, 2 overlap pages and the previous
  result, ROLLING_PROMPT, rolling_starts checks and rolling_checks.json.
  `--boundaries review` keeps the whole-document review. 40 offline tests
  pass. No live request was made.

- 2026-12-18 - Extended .gitignore for GitHub: scans, images, OCR and model
  outputs, secrets, Python caches, editor and OS files. Only code, tests and
  docs (26 files) are tracked.

- 2026-12-18 - Removed Pass A (rolling batches) from the OpenAI-only run. It now
  makes one review request and one request per deed. 33 offline tests pass.
  No live request was made.

- 2026-12-18 - Documented all nine prompt constants and their callers.
  All nine string values stayed identical and 33 offline tests passed.

- 2026-12-18 - Modularized the OpenAI workflow and added an offline test for request sequencing and deed isolation.

- 2026-12-18 - OpenAI-only: one extraction request per deed, quoted and
  page-checked certificate and registration numbers, ranges ending before the
  next start, and `final_output.json` labelled NEW DEED 1..N. 32 offline tests
  pass. No live request was made.

- 2026-12-18 - Added shared deed-identity prompt rules, per-deed identifiers and
  a report-only coverage check to the OpenAI-only run after it dropped a
  repeated-looking deed. 23 offline tests pass. No live request was made.

- 2026-12-18 - Documented automatic verification only for the joint workflow.

- 2026-12-18 - Restored the general prompt and removed manual boundary overrides.

- 2026-12-18 — Added offline reviewed replay and provisional evidence handling
  after all model starts failed quote validation. Verified the six individual
  JSON files against the combined export and checked full page coverage.

- 2026-12-18 — Fixed sparse verification page matching, added coverage
  diagnostics and preserved the existing eight-batch checkpoint for resume.

- 2026-12-18 — Added an opt-in single-call joint pipeline with active JSON,
  local evidence checks, selective verification and strict per-deed exports.
  The default OCR command and existing standalone splitter remain available.

- 2026-12-18 — Added configurable multilingual rules, alternatives for unstamped
  deeds, per-decision evidence and tests for unfamiliar or ambiguous formats.

- 2026-12-18 — Added a standalone two-pass deed splitter, synthetic tests and
  private local reports. OCR and its entry point remain unchanged.

- 2026-12-17 — Added immediate per-page text files alongside the existing
  combined outputs so interrupted runs retain completed pages.

- 2026-12-17 — Split the original PaddleOCR-VL script and formatter into seven
  modules with one root entry point. Kept the original prompt and retry order.
  Moved the PDF into `input/` and retained earlier results under `output/`.
  Replaced the launcher that depended on a missing GLM-OCR environment.
- 2026-12-17 — Established this README as the shared handoff and added
  instructions in AGENTS.md to maintain it as the project changes.
