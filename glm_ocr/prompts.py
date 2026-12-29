"""GLM-OCR task prompts.

GLM-OCR is trained on fixed task prompts, not free instructions: a long
written prompt makes it worse. "Text Recognition:" reads the whole page and
already keeps side-by-side forms as "label : value" rows (e-stamps,
circle-rate boxes). "Table Recognition:" reads only the tables."""

TASKS = {"text": "Text Recognition:", "table": "Table Recognition:"}
DEFAULT_TASK = "text"
