import datetime
import os

from doc2obsidian.models import (
    Claim,
    Concept,
    DocumentAnalysis,
    Entity,
    ExtractedDocument,
    Reference,
)
from doc2obsidian.generate import generate_notes, write_notes
from doc2obsidian.utils import note_title, normalize_tag, wikilink, yaml_frontmatter


def sample_analysis() -> DocumentAnalysis:
    return DocumentAnalysis(
        title="How to Take Smart Notes",
        summary="A book about the Zettelkasten note-taking method.",
        key_ideas=["Writing is thinking.", "Notes should be atomic."],
        concepts=[Concept("Zettelkasten", "A network of atomic, linked notes.")],
        theories=[Concept("Spaced Repetition", "Review at increasing intervals.")],
        entities=[Entity("Niklas Luhmann", "person")],
        claims=[Claim("Good notes beat good memory.", "Luhmann published prolifically.")],
        questions=["Does this scale to teams?"],
        related_topics=["Personal Knowledge Management"],
        tags=["productivity", "topic/note-taking"],
        references=[Reference("Publisher page", "https://example.com/book")],
        aliases=["Smart Notes"],
        analyzer="heuristic",
    )


def sample_doc() -> ExtractedDocument:
    return ExtractedDocument(
        text="...", title="How to Take Smart Notes",
        source_type="pdf", source_name="smart-notes.pdf",
    )


def test_generate_main_note_structure():
    notes = generate_notes(sample_analysis(), sample_doc(), created=datetime.date(2026, 7, 4))
    main = notes["How to Take Smart Notes.md"]
    assert main.startswith("---\n")
    assert "source_type: pdf" in main
    assert "created: 2026-07-04" in main
    assert "  - source" in main
    assert "  - topic/note-taking" in main
    assert "## Overview" in main
    assert "- [[Zettelkasten]] — A network of atomic, linked notes." in main
    assert "- [[Spaced Repetition]]" in main
    assert "- People: [[Niklas Luhmann]]" in main
    assert "> [!note]" in main
    assert "> Good notes beat good memory." in main
    assert "- [[Personal Knowledge Management]]" in main
    assert "- [Publisher page](https://example.com/book)" in main


def test_generate_atomic_notes():
    notes = generate_notes(sample_analysis(), sample_doc())
    atomic = notes[os.path.join("concepts", "Zettelkasten.md")]
    assert "# Zettelkasten" in atomic
    assert "A network of atomic, linked notes." in atomic
    assert "- [[Spaced Repetition]]" in atomic  # neighbor link
    assert "## Seen In" in atomic
    assert "- [[How to Take Smart Notes]]" in atomic


def test_write_notes_merges_seen_in(tmp_path):
    vault = str(tmp_path)
    write_notes(generate_notes(sample_analysis(), sample_doc()), vault)

    # Second document mentioning the same concept must not overwrite the note.
    analysis2 = sample_analysis()
    analysis2.title = "Digital Gardening"
    doc2 = ExtractedDocument(text="...", title="Digital Gardening",
                             source_type="md", source_name="garden.md")
    write_notes(generate_notes(analysis2, doc2), vault)

    atomic = (tmp_path / "concepts" / "Zettelkasten.md").read_text()
    assert atomic.count("# Zettelkasten") == 1
    assert "- [[How to Take Smart Notes]]" in atomic
    assert "- [[Digital Gardening]]" in atomic


def test_note_title_strips_forbidden_chars():
    # ?, ", [], # are stripped: they break Windows filenames or Obsidian links.
    assert note_title('What is "PKM"? [draft] #1') == "What is PKM draft 1"
    assert note_title("spaced repetition") == "Spaced Repetition"
    assert note_title("GTD Workflow") == "GTD Workflow"  # acronym preserved


def test_wikilink_and_tags():
    assert wikilink("zettelkasten") == "[[Zettelkasten]]"
    assert normalize_tag("# Topic / Note Taking") == "topic/note-taking"


def test_yaml_frontmatter_quotes_specials():
    fm = yaml_frontmatter({"title": "Notes: a study", "tags": ["a", "b"]})
    assert 'title: "Notes: a study"' in fm
    assert fm.startswith("---") and fm.endswith("---")
