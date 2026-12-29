"""Run local OCR (PaddleOCR-VL or GLM-OCR), opt into OpenAI-only processing of existing OCR pages,
or turn an OpenAI result into GIS records (and load them into PostgreSQL/PostGIS)."""
import argparse
from pathlib import Path

from paddle_ocr import config


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stage", choices=["ocr", "openai-only", "gis"], default="ocr")
    cli.add_argument("--engine", choices=["paddle", "glm"], default="paddle",
                     help="OCR model: paddle (PaddleOCR-VL, output/) or glm (GLM-OCR, output/glm_ocr/)")
    cli.add_argument("--task", choices=["text", "table"],
                     help="GLM-OCR only: text = whole page (default), table = tables only")
    cli.add_argument("--fast", action="store_true",
                     help="GLM-OCR only: skip the second, zoomed reading of pages with land numbers")
    cli.add_argument("--input-dir", type=Path,
                     help="openai-only: numbered OCR page folder; gis: openai_only result folder")
    cli.add_argument("--load-db", action="store_true",
                     help="gis only: also load the records into PostgreSQL (DATABASE_URL in .env)")
    cli.add_argument("--output-dir", type=Path, help="Private openai-only result directory")
    cli.add_argument("--resume", type=Path, help="Interrupted openai-only result folder to continue")
    cli.add_argument("--allow-openai-upload", action="store_true",
                     help="Authorize sending OCR text and earlier answers to OpenAI")
    cli.add_argument("--free-usage-confirmed", action="store_true",
                     help="Only use with independently verified free usage and no paid overage")
    source = cli.add_mutually_exclusive_group()
    source.add_argument("pdf", type=Path, nargs="?", help="PDF file")
    source.add_argument("--input", type=Path, help="PDF file (default: input/SALE DEED.pdf)")
    cli.add_argument("--pages", help="One-based pages, e.g. 1-10 or 6,18,20 (default: all)")
    cli.add_argument("--dpi", type=int, choices=config.DPI_CHOICES)
    args = cli.parse_args()
    if args.stage == "gis":
        if (args.pdf or args.input or args.pages or args.dpi or args.engine != "paddle" or args.task or args.fast
                or args.output_dir or args.resume or args.allow_openai_upload or args.free_usage_confirmed):
            cli.error("--stage gis reads an openai_only result folder: use --input-dir (and --load-db).")
        if not args.input_dir or not args.input_dir.is_dir():
            cli.error("--stage gis needs --input-dir, e.g. output/openai_only/<run>.")
        from gis_export.export import run as export
        export(args.input_dir, args.load_db)
        return
    if args.load_db:
        cli.error("--load-db is for --stage gis.")
    if args.stage == "openai-only":
        if args.pdf or args.input or args.pages or args.dpi or args.engine != "paddle" or args.task or args.fast:
            cli.error("OpenAI-only reads --input-dir, not PDF rendering options.")
        if not args.allow_openai_upload or not args.free_usage_confirmed:
            cli.error("No data sent. OpenAI-only requires --allow-openai-upload and "
                      "--free-usage-confirmed. Stop if costs or free availability are unclear.")
        from deed_processing.pipeline import run_fresh
        source_dir = args.input_dir or config.OUTPUT_DIR / "SALE DEED"
        if args.resume and not args.resume.is_dir():
            cli.error(f"--resume folder not found: {args.resume}")
        print(run_fresh(source_dir, args.output_dir or config.OUTPUT_DIR / "openai_only" / source_dir.name,
                        resume=args.resume))
        return
    if args.input_dir or args.output_dir or args.resume or args.allow_openai_upload or args.free_usage_confirmed:
        cli.error("Use --stage openai-only with these options.")
    pdf, dpi = args.input or args.pdf or config.DEFAULT_PDF, args.dpi or config.DEFAULT_DPI
    if args.engine == "glm":
        from glm_ocr import config as glm_config
        from glm_ocr.pipeline import run
        glm_config.SECOND_READ = not args.fast
        run(pdf, args.pages, dpi, args.task or "text")
        return
    if args.task or args.fast:
        cli.error("--task and --fast are for --engine glm.")
    from paddle_ocr.pipeline import run
    run(pdf, args.pages, dpi)


if __name__ == "__main__":
    main()
