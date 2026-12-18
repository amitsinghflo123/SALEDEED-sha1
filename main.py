"""Run local PaddleOCR or opt into joint OpenAI processing of existing OCR pages."""
import argparse
from pathlib import Path

from paddle_ocr import config


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stage", choices=["ocr", "joint", "openai-only"], default="ocr")
    cli.add_argument("--input-dir", type=Path, help="Numbered OCR page folder for joint processing")
    cli.add_argument("--output-dir", type=Path, help="Private joint result directory")
    cli.add_argument("--resume", action="store_true")
    cli.add_argument("--allow-openai-upload", action="store_true",
                     help="Authorize sending OCR text, active JSON and verification evidence to OpenAI")
    cli.add_argument("--free-usage-confirmed", action="store_true",
                     help="Only use with independently verified free usage and no paid overage")
    source = cli.add_mutually_exclusive_group()
    source.add_argument("pdf", type=Path, nargs="?", help="PDF file")
    source.add_argument("--input", type=Path, help="PDF file (default: input/SALE DEED.pdf)")
    cli.add_argument("--pages", help="One-based pages, e.g. 1-10 or 6,18,20 (default: all)")
    cli.add_argument("--dpi", type=int, choices=config.DPI_CHOICES)
    args = cli.parse_args()
    if args.stage in ("joint", "openai-only"):
        if args.pdf or args.input or args.pages or args.dpi:
            cli.error("Joint processing reads --input-dir, not PDF rendering options.")
        source_dir = args.input_dir or config.OUTPUT_DIR / "SALE DEED"
        folder = args.output_dir or config.OUTPUT_DIR / "joint" / source_dir.name
        if not args.allow_openai_upload or not args.free_usage_confirmed:
            cli.error("No data sent. Joint processing requires --allow-openai-upload and "
                      "--free-usage-confirmed. Stop if costs or free availability are unclear.")
        if args.stage == "openai-only":
            if args.resume:
                cli.error("OpenAI-only starts a fresh run. Omit --resume.")
            from run_openai import run_fresh
            print(run_fresh(source_dir, args.output_dir or config.OUTPUT_DIR / "openai_only" / source_dir.name))
            return
        from deed_processing.client import make_client
        from deed_processing.pipeline import run
        model, request = make_client()
        print(run(source_dir, folder, model, request, args.resume))
        return
    if args.input_dir or args.output_dir or args.resume or args.allow_openai_upload or args.free_usage_confirmed:
        cli.error("Use --stage joint with joint processing options.")
    from paddle_ocr.pipeline import run
    run(args.input or args.pdf or config.DEFAULT_PDF, args.pages, args.dpi or config.DEFAULT_DPI)


if __name__ == "__main__":
    main()
