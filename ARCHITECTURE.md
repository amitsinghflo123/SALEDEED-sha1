# How a scanned page becomes a sale deed record

Source walkthrough, updated 29 December 2026. All examples are illustrative.
For setup and commands see [README.md](README.md).

Start in [main.py](main.py). One invocation runs **one stage**. Files on disk
connect the stages, so any stage can be rerun without repeating the others.

```text
                                 main.py  --stage ?
             ┌──────────────────────────┼──────────────────────────────┐
        ocr (default)               openai-only                        gis
             │                          │                               │
        Input PDF              page_NNN.txt folder             final_output.json
             │                          │                    + conflicts.json
   --engine paddle | glm        Sort by page number                     │
   (qwen_ocr.py: Qwen3-VL)              │                     normalize.py: khasra
             │                  Build a batch <──────────┐    split, sq m, village key
        Render page (240 DPI)          │                 │              │
             │                  One OpenAI request       │     gis_output.json
        Local model via Ollama  (Structured Outputs)     │     gis_output.geojson
             │                    /           \          │              │
        Loop / cut-off check   Page         Deed         │       --load-db?
        retry: contrast,       decisions    records      │              │
        then split in two         \           /          │     PostgreSQL + PostGIS
             │                  Save batch_NN.json       │     sale_deeds, conflicts
        (GLM: zoomed second           │                  │
         reading of land numbers) Merge into deeds        │
             │                        │                  │
        page_NNN.txt            More pages? ── yes ──────┘
        (+ review.txt for GLM)        │ no
                                Ranges + Python validation
                                (each deed's own pages)
                                      │
                         final_output.json + conflicts.json
```

[web_app.py](web_app.py) is a local FastAPI viewer. It starts the same
`main.py` / `qwen_ocr.py` commands in the background, one at a time, and reads
their output files. It never talks to OpenAI by itself.

**Three terms to keep separate.** A page is one PDF page. A batch is a group
of pages sent together. A deed is one sale transaction. A deed can span
several batches, and a single batch can contain multiple deeds.

## 1. Follow the entry point

[main.py](main.py) uses argparse to read terminal options. The
`if __name__ == "__main__"` line starts `main()` when the file is run directly.

| Selection | Function called | What it reads |
|---|---|---|
| Default or `--stage ocr` | [pipeline.run](paddle_ocr/pipeline.py) | PDF, optional page selection and DPI |
| `--engine glm` | [glm_ocr.pipeline.run](glm_ocr/pipeline.py) | Same as above, GLM-OCR model |
| `--stage openai-only` | [run_fresh](deed_processing/pipeline.py) (or `load_saved` with `--resume`) | Folder of existing OCR pages |
| `--stage gis` | [gis_export.export.run](gis_export/export.py) | An openai_only result folder |

The default OpenAI input is `output/SALE DEED/`. A second OCR run may
produce `output/SALE DEED.2/`. Use `--input-dir` to select that folder.
The program does not search for the newest run. See [README](README.md)
for commands and the required explicit upload permission and confirmed free usage.
The two permission flags cannot verify billing.

## 2. Local OCR, one page at a time

All files in this section are in [paddle_ocr](paddle_ocr/).
[glm_ocr/](glm_ocr/) (`main.py --engine glm`) has the same seven files for
GLM-OCR: own model, task prompts (`Text Recognition:` / `Table Recognition:`),
a model reload every 6 readings, no label re-pairing, output in `output/glm_ocr/`.
Pages with land numbers are read a second time, zoomed; a number that differs
replaces the first one in the page text and is noted in the folder's `review.txt`.
[qwen_ocr.py](qwen_ocr.py) reuses the paddle_ocr files with Qwen's model, prompt
and `output/qwen_ocr/`.

| File | What to follow in the code | Why it exists |
|---|---|---|
| [config.py](paddle_ocr/config.py) | Default PDF, output directory, 240 DPI, model, port 11434 and token limits | Keeps local OCR settings together |
| [pdf_converter.py](paddle_ocr/pdf_converter.py) | `selection()` expands ranges. `iter_pages()` renders PDF index `n-1` and yields page number `n` with an RGB image | Keeps original page numbers and renders one image at a time |
| [prompts.py](paddle_ocr/prompts.py) | `OCR_PROMPT = "OCR:"` | Asks PaddleOCR to read the image. Deed decisions happen later |
| [ocr_engine.py](paddle_ocr/ocr_engine.py) | `warm_up()` sends a small blank image once. `recognize()` encodes a PNG, sends it to local Ollama and collects streamed text | Returns text plus a stop reason |
| [image_processing.py](paddle_ocr/image_processing.py) | `enhance()` increases contrast. `halves()` looks for a light horizontal strip near the middle | Gives faint or long pages another chance while reducing cuts through text |
| [text_processing.py](paddle_ocr/text_processing.py) | `loop_start()` detects repeating endings. `counting()` catches repeating numbered lines. `structure()` formats labels and rows. `document()` adds page headings | Stops runaway generation and makes text easier to read |
| [pipeline.py](paddle_ocr/pipeline.py) | `run()` coordinates the steps, times each reading, calls `read_page()`, `save_page()` and `save_results()` | Saves each finished page immediately and combined reports at the end |

**How recovery works.** A normal, nonempty reading returns `stop`. Otherwise
the pipeline tries an enhanced image, then two halves. Success gives
`enhanced` or `split`. If both recovery methods fail, the longest available
reading receives a `partial` warning. No usable text gives `failed` and
`[No text recognized]`. A normal stop still allows OCR mistakes.

The next stage reads the **formatted** `page_001.txt`, `page_002.txt`, etc.
It never opens the PDF, raw transcript, combined text, timing CSV or review notes.
Warnings inside individual page files travel with the text. A formatting
mistake can therefore affect extraction.

## 3. Build the OpenAI request

[main.py](main.py) calls `pipeline.run_fresh()`. Each batch makes one request
for both deed boundaries and fields. The next batch needs the preceding result.

| Module | Responsibility |
|---|---|
| [__init__.py](deed_processing/__init__.py) | Marks the package. Importing the package alone starts no work |
| [config.py](deed_processing/config.py) | Loads environment settings and validates batch size, overlap and reasoning effort |
| [client.py](deed_processing/client.py) | Authenticates and sends structured OpenAI requests with optional LangSmith tracing |
| [pages.py](deed_processing/pages.py) | Reads page files, builds windows and saves JSON atomically |
| [prompts.py](deed_processing/prompts.py) | Combines nine instruction blocks into one prompt |
| [schemas.py](deed_processing/schemas.py) | Defines Pydantic types for the answer and field template |
| [context.py](deed_processing/context.py) | Builds the five request inputs and summarizes closed deeds |
| [merger.py](deed_processing/merger.py) | Keeps closed deeds and updates the open deed in page order |
| [validation.py](deed_processing/validation.py) | Checks conflicts against OCR and applies existing field corrections |
| [reports.py](deed_processing/reports.py) | Calculates final ranges and writes the two reports |
| [pipeline.py](deed_processing/pipeline.py) | Coordinates the batch loop, saved answers and resume |

1. [pages.read_pages()](deed_processing/pages.py) finds numbered UTF-8 files,
   rejects zero or duplicate page IDs and sorts numerically. It allows gaps.
2. [client.open_client()](deed_processing/client.py) uses settings loaded by config.py from the root
   `.env`. The key authenticates requests. `OPENAI_MODEL` selects the model
   and defaults to `gpt-4.1-mini`. The key stays outside the prompt.
3. `fresh_folder()` reserves a new output directory. `run_batches()` starts
   with `previous = {}` and loops through `pages.windows()`.
4. `windows()` yields two lists of page numbers. `entries()` turns each
   number into a pair of page ID and OCR text. `empty_fields()` builds a
   blank record from the Pydantic schema.
5. The nested `call()` function passes the request to
   [client.request_structured()](deed_processing/client.py). This is where
   `client.responses.parse()` actually contacts OpenAI.

| API argument | Content | Question it answers |
|---|---|---|
| `instructions` | `ROLLING_PROMPT` | What should the model do? |
| `input` | Batch payload serialized as JSON | Which pages and prior records should it use? |
| `text_format` | `Rolling` schema | What structure must the answer have? |

The client sets `store=False`, a 120-second timeout and zero automatic retries.
Python explicitly sends context again on each call. There is no conversation ID.

### Example of a 78-page input

Batch size and overlap default to 20 and 3 (`BATCH_SIZE`, `OVERLAP` in
[config.py](deed_processing/config.py)); `OPENAI_BATCH_SIZE` and `OPENAI_OVERLAP` in `.env`
override them. A resumed run keeps the batch size of its batch_01.json.
The overlap provides nearby original wording. The previous result carries
structured information about deeds that began much earlier.

| Call | Context pages | New pages requiring decisions | Previous result |
|---|---|---|---|
| 1 | None | 1-20 | Empty |
| 2 | 18-20 | 21-40 | Context after call 1 |
| 3 | 38-40 | 41-60 | Context after call 2 |
| 4 | 58-60 | 61-78 | Context after call 3 |

A fresh run makes four calls for 78 pages at the default size of 20.
A resume reuses completed batches. Local OCR calls are separate.

**The five payload keys in call 2**

| Key | Example content | Purpose |
|---|---|---|
| `targets` | Twenty page IDs and their OCR text | New text to process |
| `required_decision_pages` | IDs 21 through 40 | Pages that need decisions |
| `overlap_pages` | Text of pages 18 through 20 | Read across the batch boundary |
| `previous_result` | Open deed, next number and earlier identifiers | Continue the open sale and distinguish earlier sales |
| `empty_field_template` | Empty arrays, nulls and nested rate object | Start each new deed with empty fields |

## 4. Understand the prompt

[deed_processing/prompts.py](deed_processing/prompts.py) assembles **one**
instruction string. Python comments explain the code locally. Only the
assembled string goes into `instructions`.

```python
ROLLING_PROMPT = (ROLE + BATCH_INPUT + PAGE_EVIDENCE + NEW_DEED_RULES + NEW_DEED_START
                  + CHECKLIST + FIELDS + SELF_CHECK + OUTPUT)
```

| Part | Main job |
|---|---|
| `ROLE` | Identify present sales across formats and languages |
| `BATCH_INPUT` | Explain target pages, overlap and previous context |
| `PAGE_EVIDENCE` | Identify page types and printed identifiers |
| `NEW_DEED_RULES` | Apply the six relationship rules below |
| `NEW_DEED_START` | Start each new sale with empty fields |
| `CHECKLIST` | Collect identifiers and execution details |
| `FIELDS` | Explain each extracted value |
| `SELF_CHECK` | Ask the model to check its work |
| `OUTPUT` | Return the open and new deeds with parties and conflicts |

**Seven signals** describe why the model thinks a new sale starts.
`STAMP_FRONT` identifies a stamp front, `DEED_TITLE` a fresh title,
`EXECUTION_CLAUSE` the opening statement of the current sale,
`NEW_IDENTIFIER` a different identifying number, `NEW_PARTIES` a fresh
introduction of parties, `COVER_SHEET` front matter and `SHARED_PAGE` a page
containing parts of two sales. A signal supports an explanation. It does
not automatically authorize a split.

### What the model is asked to do on each page

The **open deed** is the transaction being followed from the previous page.
The model first labels the page type, collects identifiers printed on that
page, checks for a fresh opening clause and writes an `identity_test`
comparison against the open deed. It then assigns a relationship and deed number.

| Rule | Situation | Requested decision |
|---|---|---|
| R1 | A different stamp front appears after the open deed's execution clause | Start a new deed. Extra stamp papers before execution can belong together |
| R2 | A second independent opening clause appears | Start a new deed at its earlier stamp front when visible, otherwise at the clause |
| R3 | A registration page appears | Attach the first registration to the open sale. Flag a conflicting one as uncertain |
| R4 | No deed is open and the first sale's stamp, title or opening appears | Start the first deed |
| R5 | Body, schedule, photo, form, signature or ordinary blank page | Continue the open deed |
| R6 | An unreadable page could hide a new opening | Mark uncertain and associate it with the open deed |

Only stamp fronts, cover sheets and title or execution pages are eligible
for `NEW_DEED` under the detailed instructions. A reference to an older sale
inside the ownership history is a common false start.

**Worked example across batches.** Suppose a new stamp on page 20 starts
deed 2. The next batch sees pages 18 through 20 again and gets deed 2 in
full. An opening clause on page 21 can fill deed 2's checklist without
starting deed 3. Deed 1 stays in Python and ends on page 19.

**Self-check.** The prompt asks the model to look for multiple execution
clauses or registrations, reused certificates, misplaced stamp fronts,
gaps and values copied from neighbouring deeds. It asks for doubts when
evidence conflicts. This happens inside the same response. There is no
independent second opinion or automatic follow-up on `UNCERTAIN`.

## 5. Read the response schema

[schemas.py](deed_processing/schemas.py) defines the JSON structure using
Pydantic. Indentation below means “contains”.

```text
Rolling
  page_decisions[]  -> PageCall for each new page requested
    page, page_type, certificate_numbers_on_page, registration_numbers_on_page
    execution_clause_on_page, identity_test, relationship, deed_number
  deeds[]           -> SaleDeed for the open and new sales
    deed_number, start_page, end_page, why_new_deed, signals
    checklist       -> Checklist
    fields          -> SaleFields
    conflicts[]     -> competing values with page references
    doubts[]        -> unresolved problems
```

The checklist stores stamp numbers and front pages, registration numbers,
title, opening words, execution page and date. It helps identify the sale.
The fields describe what was sold, who was involved and the prices.

| Fields | Meaning |
|---|---|
| `seller_name`, `buyer_name` | Lists of `Party` objects. Example `{"name":"Example Company","represented_by":"Example Director"}`. A representative is recorded under the party |
| `bigha`, `biswa`, `khasra_number` | Land area components and survey identifiers. Keep fractions as strings in the identifier list |
| `selling_price`, `consideration_amount` | Agreed price and explicitly stated total consideration |
| `circle_rate_per_area`, `circle_rate_amount` | A `Rate` with amount and unit, and the total assessed value |
| `sale_deed_date` | Execution date in YYYY-MM-DD form |
| `buyer_address`, `village`, `property_address`, `intended_land_use` | Buyer location, revenue estate, property location and explicit use |

The prompt calls these “15 fields”. The JSON has **14 top-level field keys**,
or 15 values when counting the two parts of the rate separately. `Deed`
defines the base template. `SaleFields` overrides the two party lists with
structured objects. `Strict` forbids extra keys and enforces types. A validator
checks the sale date. These checks cannot establish whether a number actually
appears in the OCR or whether every page was classified exactly once.

## 6. Save, carry forward and report

1. `call()` saves the parsed response as `batch_01.json`, etc. The
   `model_dump()` method turns a Pydantic object into ordinary Python data.
   [pages.save()](deed_processing/pages.py) writes a temporary file before replacing the destination.
2. Each answer holds only the deeds with a page in its batch: the open deed,
   updated, and any new deeds. [merge_deeds()](deed_processing/merger.py) adds them to
   the deeds found so far, telling deeds apart by pages, not numbers:
   earlier (closed) deeds stay unchanged, even if the model repeats them; the
   open deed is replaced by its new version, or kept if the answer forgot
   it; a deed starting after the pages already read is new. All deeds are
   then renumbered 1, 2, 3 ... in page order. A returned record replaces its
   entire earlier version; there is no field-by-field merge.
3. [carried()](deed_processing/context.py) builds the next `previous_result`: the open
   deed in full, one line per earlier deed (number, pages, certificate and
   registration numbers) and `next_deed_number`. The saved batch JSON is the
   model's own answer, so it lists only that batch's deeds; a resume replays
   the saved answers through the same merge.
4. [reports.write_report()](deed_processing/reports.py) sorts the retained
   deeds by start page, numbers the report blocks and computes the ranges.
   If starts are 1 and 13 in a continuous 20-page file, the ranges are
   1–12 and 13–20. The model's proposed end pages are replaced.
5. `validation.validate_deeds()` normalizes registration numbers, removes
   conflicting survey readings and checks amounts against the OCR. Corrections
   are reflected in the final record. `conflict_report()` collects model and
   Python findings in `conflicts.json`. Saved batches remain unchanged.
6. `final_output.json` contains source, model, page and deed totals, then
   `NEW SALE DEED 1`, `NEW SALE DEED 2`, etc. Each block contains pages,
   reason, signals, checklist, fields and doubts. `print_summary()` prints
   a short summary. Look in the batch files for individual page decisions.

## 7. GIS export and the database

[gis_export/](gis_export/) needs no LLM and no network except the local database.

| File | What it does |
|---|---|
| [normalize.py](gis_export/normalize.py) | `deed_record()` turns one deed into a GIS record: `deed_id` (first stamp certificate), state and tehsil found in the address, village name and `village_key`, parties, `parse_khasra()` (splits `12 & 13 (2-00)` into parcels, reads `(a-b)` as bigha-biswa, `min` as partial, sq yd/sq m in brackets), area in sq m (Delhi: 1 acre = 4.8 bigha = 96 biswa), money, review status. `geojson()` builds the map layer without names or addresses |
| [database.py](gis_export/database.py) | `connect()` reads `DATABASE_URL` from `.env` and creates the database if missing. `SCHEMA` creates the PostGIS extension and two tables. `deed_row()` and `conflict_rows()` build the rows; `load()` upserts by `deed_id`, removes deeds of the same PDF that no longer exist and keeps a joined `geom` |
| [export.py](gis_export/export.py) | Reads `final_output.json`, writes the two GIS files, prints one line per deed and calls `load()` with `conflicts.json` when `--load-db` is given |

```text
sale_deeds   one row per deed: the 14 fields (names, khasra as text[]), pages,
             state, tehsil, area_sqm, registration and certificate numbers,
             parcels jsonb, review_status, conflict_count, doubts,
             geom MultiPolygon 4326 (empty until a khasra map is joined)
conflicts    one row per conflicting value: deed_id, field, value, page,
             used_value, reason, found_by (model / python)
```

## 8. Trace a problem

| Symptom | Where to look first |
|---|---|
| Wrong OCR wording | Numbered text file, raw OCR, then `paddle_ocr/text_processing.py` |
| Unexpected pages in a batch | Input folder, `pages.windows()` and the two constants in `deed_processing/config.py` |
| Two sales merged | First affected batch's `identity_test`, `relationship` and checklist, then the prompt rules |
| A field changes later | Compare the same deed number across consecutive batch files. A later answer can overwrite it |
| Wrong final range | Compare starts with `reports.py`. The last end uses the highest selected page. Gaps still count toward range lengths |
| Request fails | Check the last saved batch. Use `--resume` with the original input and saved folder after authorization |
| Missing or odd database row | `gis_output.json` in the result folder, then `normalize.deed_record()` and `database.deed_row()` |
| GLM number changed on a page | The folder's `review.txt`, then `glm_ocr/text_processing.use_second_numbers()` |

**Known limits.** Shared pages cannot be represented precisely by the final
non-overlapping ranges. Resume compares page numbers only. Use the same OCR
content and settings. When enabled, LangSmith tracing can transmit request
and response content to a separate service.

**Supporting files.** Each package's `__init__.py` marks the package.
[requirements.txt](requirements.txt) lists PyMuPDF for rendering, Pillow for
images, OpenAI for transport, Pydantic for schemas, python-dotenv for
settings, LangSmith for optional tracing, FastAPI and Uvicorn for the web
viewer and psycopg for PostgreSQL. [tests/test_openai_only.py](tests/test_openai_only.py) uses
fictional inputs to exercise batching, omitted records, party structure,
prompt expectations, the amount check, the GLM second reading and the GIS rows. It cannot measure real deed extraction accuracy.
