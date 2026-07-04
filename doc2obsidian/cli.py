"""Command-line interface: doc2obsidian INPUT [-o VAULT_DIR] [options]."""

import argparse
import sys

from .analyze import DEFAULT_MODEL, analyze
from .generate import generate_notes, write_notes
from .ingest import IngestError, extract


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="doc2obsidian",
        description="Convert any document into linked, Obsidian-ready Markdown knowledge notes.",
    )
    parser.add_argument(
        "inputs", nargs="+", metavar="INPUT",
        help="File path(s) or URL(s): pdf, docx, txt, md, html, epub, eml, images, web pages",
    )
    parser.add_argument(
        "-o", "--output", default="obsidian-notes", metavar="VAULT_DIR",
        help="Output directory (an Obsidian vault or a folder inside one). Default: ./obsidian-notes",
    )
    parser.add_argument(
        "--no-llm", action="store_true",
        help="Skip the Claude API and use the offline heuristic analyzer",
    )
    parser.add_argument(
        "--llm", action="store_true",
        help="Require the Claude API (fail instead of falling back to the heuristic analyzer)",
    )
    parser.add_argument(
        "--model", default=DEFAULT_MODEL,
        help=f"Claude model ID for extraction (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print the notes that would be created without writing files",
    )
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.llm and args.no_llm:
        print("error: --llm and --no-llm are mutually exclusive", file=sys.stderr)
        return 2

    use_llm = True if args.llm else (False if args.no_llm else None)
    exit_code = 0

    for source in args.inputs:
        try:
            doc = extract(source)
        except IngestError as exc:
            print(f"error: {exc}", file=sys.stderr)
            exit_code = 1
            continue

        try:
            analysis = analyze(doc, use_llm=use_llm, model=args.model)
        except RuntimeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            exit_code = 1
            continue

        notes = generate_notes(analysis, doc)

        if args.dry_run:
            for path, content in notes.items():
                print(f"\n===== {path} =====")
                print(content)
            continue

        written = write_notes(notes, args.output)
        print(f"{source} -> {len(written)} note(s) in {args.output}/ [{analysis.analyzer} analyzer]")
        for path in written:
            print(f"  - {path}")
        for warning in doc.warnings:
            print(f"  ! {warning}")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
