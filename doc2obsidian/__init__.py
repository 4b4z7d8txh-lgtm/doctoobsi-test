"""doc2obsidian — convert any document into Obsidian-ready Markdown knowledge notes."""

from .models import DocumentAnalysis, ExtractedDocument
from .ingest import extract
from .analyze import analyze
from .generate import generate_notes

__version__ = "0.1.0"

__all__ = [
    "extract",
    "analyze",
    "generate_notes",
    "DocumentAnalysis",
    "ExtractedDocument",
]
