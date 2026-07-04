"""Data models shared across the ingest → analyze → generate pipeline."""

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ExtractedDocument:
    """Raw text and provenance produced by the ingestion layer."""

    text: str
    title: str
    source_type: str  # e.g. "pdf", "docx", "html", "url", "epub", "eml", "txt", "md", "image"
    source_name: str  # original filename or URL
    warnings: List[str] = field(default_factory=list)


@dataclass
class Concept:
    name: str
    description: str = ""


@dataclass
class Entity:
    name: str
    kind: str  # "person" | "organization" | "place" | "product" | "publication" | "other"


@dataclass
class Claim:
    text: str
    context: str = ""


@dataclass
class Reference:
    title: str
    url: str


@dataclass
class DocumentAnalysis:
    """Structured knowledge extracted from a document."""

    title: str
    summary: str
    key_ideas: List[str] = field(default_factory=list)
    concepts: List[Concept] = field(default_factory=list)
    theories: List[Concept] = field(default_factory=list)
    entities: List[Entity] = field(default_factory=list)
    claims: List[Claim] = field(default_factory=list)
    questions: List[str] = field(default_factory=list)
    related_topics: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    references: List[Reference] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    analyzer: str = "heuristic"  # "llm" or "heuristic"

    def atomic_note_candidates(self) -> List[Concept]:
        """Concepts and theories that deserve their own atomic note."""
        return [c for c in (*self.concepts, *self.theories) if c.name.strip()]
