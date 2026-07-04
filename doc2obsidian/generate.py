"""Generate Obsidian-ready Markdown notes from a DocumentAnalysis.

Produces one main source note plus one atomic note per important concept or
theory. All notes use YAML frontmatter, [[wikilinks]], tags, and callouts, and
are safe to drop directly into an Obsidian vault.
"""

import datetime
import os
import re
from typing import Dict, List, Optional

from .models import Concept, DocumentAnalysis, ExtractedDocument
from .utils import dedupe_preserving_order, filename_for, note_title, wikilink, yaml_frontmatter

# Entity kind -> label used in the main note's Entities section.
_ENTITY_LABELS = [
    ("person", "People"),
    ("organization", "Organizations"),
    ("place", "Places"),
    ("product", "Products"),
    ("publication", "Publications"),
    ("other", "Other"),
]


def generate_notes(
    analysis: DocumentAnalysis,
    doc: ExtractedDocument,
    created: Optional[datetime.date] = None,
) -> Dict[str, str]:
    """Return a mapping of relative note path -> markdown content."""
    created = created or datetime.date.today()
    notes: Dict[str, str] = {}

    main_title = note_title(analysis.title)
    notes[filename_for(main_title)] = _main_note(analysis, doc, main_title, created)

    for concept in analysis.atomic_note_candidates():
        title = note_title(concept.name)
        if not title or title == main_title:
            continue
        path = os.path.join("concepts", filename_for(title))
        if path not in notes:
            notes[path] = _atomic_note(concept, analysis, main_title)
    return notes


def write_notes(notes: Dict[str, str], vault_dir: str) -> List[str]:
    """Write notes into a vault directory. Existing atomic notes are not
    overwritten — instead the source note is appended to their 'Seen In'
    section, so concepts stay deduplicated across documents."""
    written: List[str] = []
    for rel_path, content in notes.items():
        abs_path = os.path.join(vault_dir, rel_path)
        os.makedirs(os.path.dirname(abs_path) or vault_dir, exist_ok=True)
        if os.path.exists(abs_path) and os.sep + "concepts" + os.sep in os.sep + rel_path:
            if _merge_seen_in(abs_path, content):
                written.append(rel_path + " (updated)")
            continue
        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(rel_path)
    return written


# --------------------------------------------------------------------------- main note

def _main_note(
    analysis: DocumentAnalysis,
    doc: ExtractedDocument,
    main_title: str,
    created: datetime.date,
) -> str:
    fm = yaml_frontmatter({
        "title": main_title,
        "source_type": doc.source_type,
        "source_file": doc.source_name,
        "created": created.isoformat(),
        "tags": dedupe_preserving_order(["source", *analysis.tags]),
        "aliases": analysis.aliases,
    })

    sections: List[str] = [fm, "", f"# {main_title}", ""]

    if analysis.summary:
        sections += ["## Overview", "", analysis.summary.strip(), ""]

    if analysis.key_ideas:
        sections += ["## Key Ideas", ""]
        sections += [f"- {idea}" for idea in analysis.key_ideas]
        sections.append("")

    if analysis.concepts:
        sections += ["## Concepts", ""]
        for c in analysis.concepts:
            desc = f" — {c.description}" if c.description else ""
            sections.append(f"- {wikilink(c.name)}{desc}")
        sections.append("")

    if analysis.theories:
        sections += ["## Theories and Frameworks", ""]
        for c in analysis.theories:
            desc = f" — {c.description}" if c.description else ""
            sections.append(f"- {wikilink(c.name)}{desc}")
        sections.append("")

    if analysis.entities:
        sections += ["## Entities", ""]
        by_kind: Dict[str, List[str]] = {}
        for e in analysis.entities:
            by_kind.setdefault(e.kind, []).append(wikilink(e.name))
        for kind, label in _ENTITY_LABELS:
            if kind in by_kind:
                sections.append(f"- {label}: {', '.join(by_kind[kind])}")
        sections.append("")

    if analysis.claims:
        sections += ["## Important Claims", ""]
        for claim in analysis.claims:
            sections.append("> [!note]")
            sections.append(f"> {claim.text}")
            if claim.context:
                sections.append(f"> {claim.context}")
            sections.append("")

    if analysis.questions:
        sections += ["## Questions and Gaps", ""]
        sections += [f"- {q}" for q in analysis.questions]
        sections.append("")

    if analysis.related_topics:
        sections += ["## Related Notes", ""]
        sections += [f"- {wikilink(t)}" for t in analysis.related_topics]
        sections.append("")

    if analysis.references:
        sections += ["## Sources", ""]
        sections += [f"- [{r.title}]({r.url})" for r in analysis.references]
        sections.append("")

    if doc.warnings:
        sections += ["> [!warning] Processing notes"]
        sections += [f"> - {w}" for w in doc.warnings]
        sections.append("")

    return _tidy("\n".join(sections))


# --------------------------------------------------------------------------- atomic notes

def _atomic_note(concept: Concept, analysis: DocumentAnalysis, main_title: str) -> str:
    title = note_title(concept.name)
    fm = yaml_frontmatter({
        "title": title,
        "tags": ["concept", *analysis.tags[:3]],
    })

    neighbors = [
        note_title(c.name)
        for c in analysis.atomic_note_candidates()
        if note_title(c.name) not in {title, ""}
    ][:5]

    sections: List[str] = [fm, "", f"# {title}", ""]
    sections += ["## Definition", "", concept.description or f"{title} (extracted from {wikilink(main_title)} — definition to be refined).", ""]
    if neighbors:
        sections += ["## Related Concepts", ""]
        sections += [f"- {wikilink(n)}" for n in neighbors]
        sections.append("")
    sections += ["## Seen In", "", f"- {wikilink(main_title)}", ""]
    return _tidy("\n".join(sections))


_SEEN_IN_RE = re.compile(r"(## Seen In\s*\n)((?:\s*- .*\n?)*)")


def _merge_seen_in(existing_path: str, new_content: str) -> bool:
    """Append this document's wikilink to an existing atomic note's Seen In list.

    Returns True if the file was modified."""
    m_new = _SEEN_IN_RE.search(new_content)
    if not m_new:
        return False
    new_links = [ln.strip() for ln in m_new.group(2).splitlines() if ln.strip()]

    with open(existing_path, "r", encoding="utf-8") as f:
        existing = f.read()

    m_old = _SEEN_IN_RE.search(existing)
    if not m_old:
        updated = existing.rstrip() + "\n\n## Seen In\n\n" + "\n".join(new_links) + "\n"
    else:
        old_block = m_old.group(2)
        additions = [ln for ln in new_links if ln not in old_block]
        if not additions:
            return False
        insert_at = m_old.end(2)
        block = old_block.rstrip("\n")
        updated = (
            existing[: m_old.start(2)]
            + block + "\n" + "\n".join(additions) + "\n"
            + existing[insert_at:]
        )

    with open(existing_path, "w", encoding="utf-8") as f:
        f.write(updated)
    return True


def _tidy(text: str) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"
