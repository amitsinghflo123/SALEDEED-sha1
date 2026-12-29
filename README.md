# Sale deed OCR | Project handoff

Last updated 2026-12-28

## Start here

See [Architecture walkthrough](ARCHITECTURE.md) for the two stages, file
map, prompt rules, example requests and how a page reaches the JSON report.

This Windows project turns scanned sale deed PDFs into page-numbered text for
human review. Run `main.py` from the project root. The owner prefers one command
and a small set of modules so prompts, rendering and OCR can change independently.
Keep this README current when making changes. See [AGENTS.md](AGENTS.md).

**Current scope.** Local OCR produces page files. The only LLM stage is
`--stage openai-only`: rolling OpenAI batches (20 pages + 3 overlap by default) find each sale deed and
fill its fields. The joint mode and the offline splitter were removed.

**Main challenge.** The model sometimes repeats or invents text on difficult
scans. In the second saved full run, pages 6, 18 and 20 remained incomplete
after retries. Review them against the PDF before using those readings.

## Working constraints

- Keep scans and results local by default. Never include deed contents or
  secrets in project documentation. Avoid unnecessary model downloads.
- Ask and wait for explicit permission before uploading files or consuming
  cloud GPU resources, including notebook pushes, reruns and retries. Identify
  files, destination, hardware and runtime limit. Cover both actions explicitly
  if requesting upload and execution together.
- Never use paid resources. Check free quota first and stop if cost or free
  availability is unclear. For approved cloud GPU experiments prefer private
  Kaggle T4 x 2 notebooks, internet off by default, bounded runtime and verified
  shutdown. Prefer remote inputs and retrieve only small required outputs.
  For Kaggle CLI work use the kaggle-cli skill and `~/.codex/KAGGLE-GPU.md`.

Run commands from the project folder. The default input is `input/SALE DEED.pdf`.
Results go to `output/`. Keep scans and transcripts private.

## Setup

Use Python 3.12. If the virtual environment is missing, create it with
`python -m venv .venv`. Install the dependencies with
`.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

Start Ollama locally on port 11434. The configured model is
`hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF`. Check availability with
`ollama list`. A missing model requires a separate download.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

For a short run or another PDF, use one of these commands.

```powershell
python main.py --pages 1-3,6 --dpi 120
python main.py --input "D:\My Deeds\example.pdf"
```

Other local OCR models, same page files and reports, in their own folders:

```powershell
python main.py --engine glm --input "input\<pdf>"              # GLM-OCR 0.9B -> output/glm_ocr/
python main.py --engine glm --input "input\<pdf>" --task table # tables only
python qwen_ocr.py --input "input\<pdf>"           # Qwen3-VL 2B -> output/qwen_ocr/
```

Send a GLM folder to OpenAI with `--input-dir "output\glm_ocr\<folder>"`.

### Local web viewer

```powershell
python web_app.py   # then open http://127.0.0.1:8000
```

[web_app.py](web_app.py) (FastAPI) and [web/index.html](web/index.html) give
three tabs: upload a PDF (saved in `input/`, never overwriting; a same-named
file becomes `name 2.pdf`), view it in the browser's PDF viewer, start PaddleOCR-VL,
GLM-OCR or Qwen3-VL OCR on it, and read each page's OCR text next to the scanned page
(rendered from the matching PDF in `input/`, e.g. folder `SALE DEED.3` ->
`SALE DEED.pdf`); tick OCR pages and send them to OpenAI; view `final_output.json` and
`conflicts.json` in plain words: a tile per sale deed (pages, price, items to
check), then the chosen deed's seller → buyer, sale, land and government
value, a "Please check" list, and technical details folded away. It listens on 127.0.0.1 only and
starts the same `main.py` (Paddle or `--engine glm`) / `qwen_ocr.py` commands in the background, one run at
a time (logs in `output/web_logs/`). Nothing is sent to OpenAI unless the upload
box is ticked for that run. A partial selection is copied to
`output/selected_pages/<folder> pages A-B` (original page numbers kept) and
its result goes to `output/openai_only/<same name>`. `#send` or `#results` in
the address opens that tab. The page remembers its choices in the browser
(localStorage: tab, OCR model, folder, page, ticked pages, result run and deed),
so a refresh opens the same view; a folder or run that no longer exists falls
back to the first one.

If activation is disabled, run `.\.venv\Scripts\python.exe main.py` directly.
Page numbering starts at 1. Available resolutions are 120, 144, 180 and 240 DPI.
The default is 240 DPI.

## How the package works

The CLI in [main.py](main.py) calls `paddle_ocr.pipeline.run()`, or
`glm_ocr.pipeline.run()` with `--engine glm`. [glm_ocr/](glm_ocr/) has the
same seven files as [paddle_ocr/](paddle_ocr/), with GLM's model and output
folder (`config.py`), task prompts (`prompts.py`), regular model reloads
(`ocr_engine.py`) and no label re-pairing (`text_processing.py` only tidies
spacing, because GLM already writes `label : value` rows). Each file below
lives in [paddle_ocr/](paddle_ocr/).

- `config.py` defines paths, rendering defaults and model settings.
- `prompts.py` defines the OCR prompt.
- `pdf_converter.py` selects pages and renders one image at a time.
- `ocr_engine.py` warms up Ollama and streams text from the local model.
- `image_processing.py` enhances contrast and splits difficult pages.
- `text_processing.py` detects repetition and formats the transcript.
- `pipeline.py` coordinates recognition, retries, timing and output.

### How one page is processed

1. PyMuPDF renders the requested page as a PIL image. The first page triggers
   a one-time model warm-up. OCR uses the prompt `OCR:`, temperature 0, an
   8192-token context and a 4096-token full-page generation limit.
2. The engine watches the streamed response for repeated text and counting
   loops. A nonempty normal completion is accepted immediately (`stop`).
3. An empty or interrupted reading triggers a contrast-enhanced retry
   (`enhanced`). If needed, the pipeline splits near a light horizontal row
   and reads both halves with up to 3072 tokens each (`split`).
4. If recovery fails, the longest available reading is marked `partial` and
   carries an unreliable-text warning. No usable text gives `failed`. Length
   alone cannot establish accuracy.
5. The formatter can reconnect separated Delhi e-stamp and deed summary labels
   with values when counts match. It also aligns inline rows and dotted columns.
   Unfamiliar layouts may remain unformatted or pair incorrectly.

## Results

Each page is saved immediately as formatted UTF-8 text in its own file.
For example, `python main.py --pages 2,6` creates `output/SALE DEED/page_002.txt`
and `output/SALE DEED/page_006.txt` on the first run. The filename preserves
the PDF page number. Partial readings retain their warning and empty pages
contain `[No text recognized]`. Each subsequent run uses a fresh folder
such as `output/SALE DEED.2/`. The console prints the folder path.

After the selected pages finish, the pipeline writes formatted text (`.txt`),
raw OCR (`.raw.txt`), per-page statistics (`.timings.csv`) and, when needed,
review notes (`.review.txt`). Repeat runs use numbered filenames.
Check important fields against the scan even when recognition finishes normally.

Raw pages are separated by form feeds. The formatted file adds page headings.
The CSV records page, seconds, character count and result. Timings measure
recognition including retries, excluding PDF rendering and model warm-up.
If interrupted, completed page files remain available. Combined files are
written only at the end. Use `--pages` to process remaining pages in a new
folder. Runs do not automatically resume or merge.

## OpenAI-only segmentation and extraction

Use the project virtual environment. Keep the key in the private root `.env`
or environment variable `OPENAI_API_KEY`. Never paste it into chat or source.
Optional `OPENAI_MODEL` defaults to `gpt-4.1-mini`. The model must support
Structured Outputs via the Responses API. Review the [prompt](deed_processing/prompts.py).

**Live operation is gated.** The OpenAI API can incur costs. Stop unless
free use with no paid overage has been independently confirmed. The flags
are operator attestations and cannot enforce a billing cap. They are required
only after explicit approval to send the page text to OpenAI. The client
sets `store=False`, a 120-second timeout and no automatic retries. No local
GPU or Kaggle job is involved. Treat all outputs as private.

### How it works

Command (authorized runs with confirmed free usage only):
`python main.py --stage openai-only --allow-openai-upload --free-usage-confirmed`.
Each run creates a fresh directory under `output/openai_only/`. No automatic
retries. A run stopped by an API error can continue with
`--resume <that result folder>` and the same `--input-dir`: saved batches are
reused and only the missing ones are sent. Do not repeat uploads without
fresh permission.

Current design (owner's choice, 2026-12-18; checked 2026-12-26): rolling
batches do everything.
- [pipeline.py](deed_processing/pipeline.py) sends `OPENAI_BATCH_SIZE` new pages
  (default 20) per request, plus the previous batch's last `OPENAI_OVERLAP`
  pages (default 3). `previous_result` carries the open deed in full and
  only the pages, certificate and registration numbers of earlier deeds, so
  that a repeated number (copy, reference) is not taken for a new deed.
  Requests run one after another: 4 for a 78-page PDF, about 50-55 s.
- Each answer returns a decision per target page (evidence first, then
  identity_test, NEW_DEED / SAME_DEED / UNCERTAIN by rules R1-R6) and only
  the open deed and new deeds (why_new_deed, signals, checklist, 15 fields,
  conflicts, doubts). `merge_deeds` keeps closed deeds unchanged.
- [validation.py](deed_processing/validation.py) then works inside each deed's
  own pages only: drops conflict values not printed on their page or written
  the same way (amounts also in English or Hindi words), drops an amount
  conflict value that is another amount field of the same deed
  (`other_amounts`), removes from `khasra_number` a reading the model listed
  in a khasra conflict but did not use (`drop_conflict_khasras`, noted in
  doubts), adds khasra and certificate-variant checks, and cleans
  registration numbers. It also checks printed amounts and can correct a
  factor of 10 or 100 when exactly one candidate matches.
- Sellers and buyers are `{name, represented_by}`: each real party once, its
  signing director or attorney separately (`schemas.SaleFields`).
- Outputs: `batch_NN.json`, `final_output.json` (one "NEW SALE DEED N" block
  per deed) and `conflicts.json`.
- History in short: runs 6-9 (10-page batches) taught the current rules:
  facts never decide, only stamp front, cover sheet or title pages start a
  deed, numbers only from the page's own text, new deeds start empty. The
  two-pass design and the joint mode are in the first Git commit.

### Offline checks

```powershell
python -m unittest discover -s tests
```

38 tests passed on 2026-12-28. They use fictional data and a fake model, so
they check the code path, not transaction accuracy.

## OCR evidence and open work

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

## Change history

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
