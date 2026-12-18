# Sale deed OCR | Project handoff

Last updated 2026-12-18

## Start here

This Windows project turns scanned sale deed PDFs into page-numbered text for
human review. Run `main.py` from the project root. The owner prefers one command
and a small set of modules so prompts, rendering and OCR can change independently.
Keep this README current when making changes. See [AGENTS.md](AGENTS.md).

**Current scope.** Local OCR produces page files. The owner's current design
combines semantic segmentation and field extraction in one OpenAI request per
batch. All joint verification is automatic. The earlier offline
splitter is absent from this workspace.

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

If activation is disabled, run `.\.venv\Scripts\python.exe main.py` directly.
Page numbering starts at 1. Available resolutions are 120, 144, 180 and 240 DPI.
The default is 240 DPI.

## How the package works

The CLI in [main.py](main.py) calls `paddle_ocr.pipeline.run()`. Each file
below lives in [paddle_ocr/](paddle_ocr/).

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

## Joint segmentation and extraction

Use the project virtual environment. Keep the key in the private root `.env`
or environment variable `OPENAI_API_KEY`. Never paste it into chat or source.
Optional `OPENAI_MODEL` defaults to `gpt-4.1-mini`. The model must support
Structured Outputs via the Responses API. Review the [prompt](deed_processing/prompts.py)
and [exact export template](deed_processing/deed_template.json).

**Live operation is gated.** The OpenAI API can incur costs. Stop unless
free use with no paid overage has been independently confirmed. The flags
are operator attestations and cannot enforce a billing cap. Only after explicit
approval to transmit the selected page files' text, active JSON and evidence
to OpenAI, and confirmation of no cost, the invocation is

```powershell
python main.py --stage joint --input-dir "output/SALE DEED" --allow-openai-upload --free-usage-confirmed
```

This uses OpenAI-hosted inference with a 120-second SDK timeout per request.
No local GPU or Kaggle job is involved. The API client sets `store=False`.
Treat all local checkpoints and outputs as private. Use `--output-dir` to
choose a fresh destination. Add `--resume` to continue a matching checkpoint
after an interruption. Input, model or Python code changes require a fresh run.
No automatic retries. Requests interrupted before a checkpoint may be repeated
on explicit resume. Long pages can exceed model limits and stop the run.

### How the joint workflow operates

1. [pipeline.py](deed_processing/pipeline.py) sends up to ten new pages with
   three preceding pages for context and the validated active JSON. The first
   batch has no overlap. [client.py](deed_processing/client.py) requests page
   relationships and sparse field claims together. Only targets get decisions.
2. [schemas.py](deed_processing/schemas.py) enforces strict Pydantic contracts.
   [transactions.py](deed_processing/transactions.py) checks page coverage,
   quoted evidence and values before committing a checkpoint. Same-deed facts
   accumulate, new deeds reset all fields and uncertain pages interrupt assignment.
   Missing numbers break continuity. Arrays retain distinct items. Conflicting
   scalars stay null. Numeric dates are checked as day-first or ISO. Written
   dates and verbal amounts may remain unresolved. Matching text cannot prove
   the legal role of a party or the accuracy of OCR.
3. A selective pass rechecks flagged targets with surrounding context.
   Each request explicitly lists the required page IDs. Responses are aligned
   by ID. Extra verification context decisions are ignored. Missing or duplicate
   targets remain pending for explicit resume. The checkpoint records page IDs
   in `coverage_diagnostics`. Final files wait for full response coverage.
   The ledger is replayed after corrections. Persistent warnings and held pages
   remain in the reports. Clean batches receive no second pass.

Default private destination: `output/joint/<input folder name>/`.
`checkpoint.json` retains original batches and progress. `deeds_split.json`
lists assignments and unresolved pages. `split_review.json` records decisions,
quotes and warnings. Each `deed_NN.txt` preserves original page text.
`final/deed_NN.json` contains only the required fields. `gis_ready.json`
collects these objects in deed order for tabular import. It contains no geometry
or coordinates. Review flags indicate unresolved evidence. A model decision
with only partial quote support can carry provisional context, but its group
stays in `provisional/` and `provisional.json` pending review. Field evidence
still requires an exact normalized quote. Zero exportable deeds trigger a warning.

### Model-only boundaries

The owner requires automated verification only. Do not manually verify,
correct or approve deed boundaries or extracted fields. Do not require a
human sign-off. Keep unsupported results unresolved. Upload permission and
cost restrictions remain separate and unchanged.

Only the LLM can propose NEW_DEED in the joint workflow. Python validates
evidence and coverage. No manually supplied ranges, sample-specific positions
or legacy splitter decisions are used. The manual replay stage was removed.
On 2026-12-18 the existing checkpoint was re-exported offline. Its six proposed
starts have partial evidence. See provisional.json and split_review.json.
54 pages remain held and gis_ready.json has no accepted records. The prior
manual results are archived separately under archived-manual-recovery/.
The checkpoint predates this change. Use a fresh output directory for any
future authorized joint run.

### OpenAI-only workflow

For an authorized run with confirmed free usage, the command is
`python main.py --stage openai-only --allow-openai-upload --free-usage-confirmed`.
Each run creates a fresh directory under `output/openai_only/`. No resume or
automatic retries. Do not repeat uploads without fresh permission.
The OCR text is sent twice: once in full for the review and once per
assigned deed. Request count is 1 + number of deeds.

[run_openai.py](run_openai.py) coordinates the two passes. The following
modules live under [deed_processing/](deed_processing/).

- `pages.py` loads OCR, sets BATCH_SIZE and OVERLAP, and saves responses.
- [prompts.py](deed_processing/prompts.py) explains each of the nine constants
  above its definition, including why it exists and which function uses it.
  REVIEW_PROMPT and EXTRACT_PROMPT serve passes B and C. INSTRUCTIONS
  serves the joint workflow.
- `schemas.py` defines Pydantic response models for both workflows.
- `client.py` loads credentials and makes structured OpenAI requests.
- `validation.py` checks the review, derives ranges and checks identifiers and fields.
- `reports.py` assembles final_output.json and prints the summary.
- `pipeline.py` and `transactions.py` manage the separate joint workflow.

The second run (`SALE DEED.2`, 2026-12-18) completed eight batches and the
whole-document review. The batches proposed only two starts. The review found
five of six deeds. It dropped a deed whose facts repeat another deed but whose
certificate and registration numbers differ. Six pages appeared nowhere and
fourteen appeared both inside a deed and as unresolved. It also merged
conflicting khasra values within one deed and reported no doubts.

`DEED_IDENTITY` in [prompts.py](deed_processing/prompts.py), shared by the
batch and review prompts, says that equal facts never prove a copy, that a
deed's own certificate and registration numbers decide, and that no deed may
be dropped. The third run (`SALE DEED.3`) then found all six starts with
correct fields, but swapped two registration numbers between neighbouring
deeds and left each deed's trailing page out of its range.

Current flow of `run_openai.py` (two LLM passes, B and C):
1. Pass B, whole-document review: the model proposes each deed's start page.
   `check_review` writes `review_checks.json` (missing, overlapping or unknown
   pages, deeds without identifiers, identifiers shared by deeds). Report only.
2. Ranges: the model's starts are kept and each deed ends before the next
   start, so trailing blank pages stay with their deed. Earlier pages are
   unassigned.
3. Pass C, one request per deed (`deed_NN.json`) with only that deed's pages, so
   values cannot come from a neighbouring deed. Each certificate and
   registration number must give its page and an exact quote.
4. `verify_identifiers` accepts a number only if the quote is on that page,
   the page is in this deed, the value is in the quote and no other deed
   claims it. Rejected numbers are left out and listed in `review`.
   `check_fields` lists amounts, areas, khasra numbers or the date that do not
   appear in the deed's own pages. It changes nothing.
5. `final_output.json` holds one object per deed under `NEW DEED 1`,
   `NEW DEED 2` and so on: pages, verified certificate and registration
   numbers, the 15 fields, review notes, model doubts and `requires_review`.
   The console prints the same summary.

The rolling-batch pass (Pass A) was removed on 2026-12-18. Nothing read its
output, and in runs 2 and 3 it found only two and four of the six starts,
while the review found all six in runs 3 and 4. For 78 pages and six deeds a
run now makes 7 requests instead of 15.
Offline on the saved run 3 answer, the identifier check rejects both swapped
registration numbers and accepts the correct ones, and the field check
reports nothing for any of the six deeds.

### Offline checks

```powershell
python -m unittest discover -s tests
```

All 33 tests passed on 2026-12-18. The modular refactor preserved the four
prompt strings. Replaying saved responses from SALE DEED.4 reproduced
review_checks.json and final_output.json exactly. This checks compatibility,
not transaction accuracy. The raw review had overlapping page assignments.
Existing joint checkpoint fingerprints include Python source changes. Start
a fresh authorized run if the fingerprint differs.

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
through the actual local model. These were one-off OCR checks. The automated
tests under `feature_extraction/` cover splitting separately.

**Page output verification.** Replaying the second saved run in a temporary
directory produced 78 matching page files and a byte-identical combined
transcript. Simulated interruption and rerun checks verified that earlier
files survive and selected pages retain their original numbers.

**Suggested next check.** If improving recognition, compare pages 6, 18 and 20
against their scans and saved readings at the same DPI. Use pages 1, 4 and 55
to check for regressions. Record which errors changed before deciding whether
to rerun all pages. No OCR accuracy benchmark has been established.

## Change history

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
