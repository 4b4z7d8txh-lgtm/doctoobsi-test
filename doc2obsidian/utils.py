"""Small helpers: note-title normalization, filename safety, YAML emission."""

import re
import unicodedata
from typing import Iterable, List


# Characters Obsidian forbids in note names (they break file creation / linking).
_FORBIDDEN = re.compile(r'[\\/:*?"<>|#^\[\]]')
_WS = re.compile(r"\s+")


def note_title(raw: str) -> str:
    """Normalize a string into a canonical, Obsidian-friendly note title.

    Canonical titles make the same idea link to the same note across documents.
    """
    text = unicodedata.normalize("NFKC", raw).strip()
    text = _FORBIDDEN.sub("", text)
    text = _WS.sub(" ", text)
    # Title-case only fully-lowercase phrases; preserve acronyms like "OKR" or "GTD".
    if text and text == text.lower():
        text = " ".join(w if w in _SMALL_WORDS else w.capitalize() for w in text.split(" "))
        text = text[:1].upper() + text[1:]
    return text[:120].strip()


_SMALL_WORDS = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "of", "on", "or", "the", "to", "vs"}


def filename_for(title: str) -> str:
    """A safe .md filename for a note title."""
    return f"{note_title(title)}.md"


def wikilink(title: str) -> str:
    return f"[[{note_title(title)}]]"


def normalize_tag(raw: str) -> str:
    """Obsidian tags: no spaces, lowercase, `/` allowed for nesting."""
    tag = unicodedata.normalize("NFKC", raw).strip().lstrip("#").lower()
    tag = re.sub(r"\s*/\s*", "/", tag)
    tag = re.sub(r"[\s_]+", "-", tag)
    tag = re.sub(r"[^a-z0-9/\-]", "", tag)
    return tag.strip("-/")


def yaml_frontmatter(fields: "dict[str, object]") -> str:
    """Emit minimal YAML frontmatter without a YAML dependency."""
    lines: List[str] = ["---"]
    for key, value in fields.items():
        if value is None or value == [] or value == "":
            continue
        if isinstance(value, (list, tuple)):
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {_yaml_scalar(item)}")
        else:
            lines.append(f"{key}: {_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines)


def _yaml_scalar(value: object) -> str:
    text = str(value)
    # Quote anything that could confuse a YAML parser.
    if re.search(r'[:#\[\]{}&*!|>%@`"\']', text) or text != text.strip() or text.lower() in {
        "true", "false", "null", "yes", "no",
    }:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def dedupe_preserving_order(items: Iterable[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(item.strip())
    return out
