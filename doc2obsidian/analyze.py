"""Knowledge extraction: turn raw document text into a DocumentAnalysis.

Two analyzers:

* **LLM** (preferred) — uses the Claude API with structured outputs to extract
  concepts, entities, claims, questions, and links. Requires the `anthropic`
  package and credentials (ANTHROPIC_API_KEY or an `ant auth login` profile).
* **Heuristic** (fallback) — pure-stdlib extraction based on term frequency,
  sentence scoring, and capitalization patterns. Always available; used when
  the LLM is unavailable or explicitly disabled.
"""

import json
import re
from collections import Counter
from typing import List, Optional

from .models import Claim, Concept, DocumentAnalysis, Entity, ExtractedDocument, Reference
from .utils import dedupe_preserving_order, normalize_tag

DEFAULT_MODEL = "claude-opus-4-8"

# Opus 4.8 has a 1M-token context window; this cap (~200K tokens of text) keeps a
# single-request pipeline well inside it. Longer documents are truncated with an
# explicit warning rather than silently.
MAX_LLM_CHARS = 600_000


def analyze(
    doc: ExtractedDocument,
    use_llm: Optional[bool] = None,
    model: str = DEFAULT_MODEL,
) -> DocumentAnalysis:
    """Analyze a document. `use_llm=None` means auto-detect availability."""
    if use_llm is not False:
        try:
            return _analyze_llm(doc, model=model)
        except _LLMUnavailable as exc:
            if use_llm is True:
                raise RuntimeError(str(exc)) from exc
            doc.warnings.append(f"LLM analyzer unavailable ({exc}); used heuristic analyzer.")
    return _analyze_heuristic(doc)


# =========================================================================== LLM analyzer

class _LLMUnavailable(Exception):
    pass


_SYSTEM_PROMPT = """\
You are a knowledge-extraction engine for an Obsidian second-brain workflow.
Given a document, extract its knowledge into the provided JSON schema.

Rules:
- Rewrite content into clean knowledge-note language; never copy long passages.
- Prefer structured extraction over narrative. Keep every field information-dense.
- summary: 2-4 sentences capturing what the document is and argues.
- key_ideas: the document's main ideas, one concise sentence each (3-10 items).
- concepts: reusable ideas/terms central to the document. Use canonical, singular,
  Obsidian-friendly names (e.g. "Spaced Repetition", not "using spaced repetition
  techniques"). Each gets a one-sentence description in plain language.
- theories: named theories, frameworks, methods, or models (may be empty).
- entities: people, organizations, places, products, publications actually
  discussed (not passing mentions). kind must be one of: person, organization,
  place, product, publication, other.
- claims: the document's most important claims with brief supporting context.
- questions: open questions, ambiguities, or contradictions the document leaves.
- related_topics: adjacent topics/broader themes worth linking in a knowledge
  vault, named canonically (3-8 items).
- tags: 3-8 lowercase topic tags; use `/` for hierarchy (e.g. "topic/learning").
  Do not include a leading '#'.
- references: external URLs cited in or highly relevant to the document.
- aliases: alternate titles or common abbreviations for the document (may be empty).
- title: a clean, short document title (no file extensions or clutter).
Only extract what the document supports; leave lists empty rather than inventing."""


_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "key_ideas": {"type": "array", "items": {"type": "string"}},
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["name", "description"],
                "additionalProperties": False,
            },
        },
        "theories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["name", "description"],
                "additionalProperties": False,
            },
        },
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["person", "organization", "place", "product", "publication", "other"],
                    },
                },
                "required": ["name", "kind"],
                "additionalProperties": False,
            },
        },
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "context": {"type": "string"},
                },
                "required": ["text", "context"],
                "additionalProperties": False,
            },
        },
        "questions": {"type": "array", "items": {"type": "string"}},
        "related_topics": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "references": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["title", "url"],
                "additionalProperties": False,
            },
        },
        "aliases": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title", "summary", "key_ideas", "concepts", "theories", "entities",
        "claims", "questions", "related_topics", "tags", "references", "aliases",
    ],
    "additionalProperties": False,
}


def _analyze_llm(doc: ExtractedDocument, model: str) -> DocumentAnalysis:
    try:
        import anthropic
    except ImportError as exc:
        raise _LLMUnavailable(
            "the anthropic package is not installed — pip install 'doc2obsidian[llm]'"
        ) from exc

    text = doc.text
    if len(text) > MAX_LLM_CHARS:
        doc.warnings.append(
            f"Document is very long ({len(text):,} chars); analyzed the first {MAX_LLM_CHARS:,} chars."
        )
        text = text[:MAX_LLM_CHARS]

    client = anthropic.Anthropic()
    user_content = (
        f"Document title hint: {doc.title}\n"
        f"Source: {doc.source_name} ({doc.source_type})\n\n"
        f"<document>\n{text}\n</document>"
    )
    try:
        # Stream so long documents don't hit HTTP timeouts.
        with client.messages.stream(
            model=model,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            system=_SYSTEM_PROMPT,
            output_config={"format": {"type": "json_schema", "schema": _ANALYSIS_SCHEMA}},
            messages=[{"role": "user", "content": user_content}],
        ) as stream:
            response = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise _LLMUnavailable("no valid Anthropic credentials found") from exc
    except anthropic.APIConnectionError as exc:
        raise _LLMUnavailable(f"could not reach the Anthropic API: {exc}") from exc

    if response.stop_reason == "refusal":
        raise _LLMUnavailable("the model declined to process this document")

    raw = next((b.text for b in response.content if b.type == "text"), None)
    if raw is None:
        raise _LLMUnavailable("the model returned no text content")
    data = json.loads(raw)
    return _analysis_from_json(data, doc)


def _analysis_from_json(data: dict, doc: ExtractedDocument) -> DocumentAnalysis:
    return DocumentAnalysis(
        title=(data.get("title") or doc.title).strip(),
        summary=data.get("summary", "").strip(),
        key_ideas=[s.strip() for s in data.get("key_ideas", []) if s.strip()],
        concepts=[Concept(c["name"].strip(), c.get("description", "").strip())
                  for c in data.get("concepts", []) if c.get("name", "").strip()],
        theories=[Concept(c["name"].strip(), c.get("description", "").strip())
                  for c in data.get("theories", []) if c.get("name", "").strip()],
        entities=[Entity(e["name"].strip(), e.get("kind", "other"))
                  for e in data.get("entities", []) if e.get("name", "").strip()],
        claims=[Claim(c["text"].strip(), c.get("context", "").strip())
                for c in data.get("claims", []) if c.get("text", "").strip()],
        questions=[q.strip() for q in data.get("questions", []) if q.strip()],
        related_topics=dedupe_preserving_order(data.get("related_topics", [])),
        tags=dedupe_preserving_order(
            normalize_tag(t) for t in data.get("tags", []) if normalize_tag(t)
        ),
        references=[Reference(r.get("title", r["url"]).strip(), r["url"].strip())
                    for r in data.get("references", []) if r.get("url", "").strip()],
        aliases=[a.strip() for a in data.get("aliases", []) if a.strip()],
        analyzer="llm",
    )


# =========================================================================== heuristic analyzer

_STOPWORDS = set("""
a about above after again against all am an and any are as at be because been
before being below between both but by can did do does doing down during each
few for from further had has have having he her here hers herself him himself
his how i if in into is it its itself just me more most my myself no nor not
now of off on once only or other our ours ourselves out over own same she so
some such than that the their theirs them themselves then there these they
this those through to too under until up very was we were what when where
which while who whom why will with you your yours yourself yourselves would
should could may might must shall also one two new use used using like get
""".split())

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s)\]>\"']+")
_CAP_PHRASE_RE = re.compile(r"\b(?:[A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+){0,3})\b")


def _analyze_heuristic(doc: ExtractedDocument) -> DocumentAnalysis:
    # Drop markdown heading lines (titles, not prose) and join wrapped lines
    # so sentence splitting works on clean text.
    text = re.sub(r"^#{1,6}\s+.*$", "", doc.text, flags=re.MULTILINE)
    text = re.sub(r"[ \t]*\n(?!\n)", " ", text).strip()

    words = re.findall(r"[a-zA-Z][a-zA-Z\-']+", text.lower())
    freq = Counter(w for w in words if w not in _STOPWORDS and len(w) > 3)
    top_terms = [w for w, _ in freq.most_common(12)]

    sentences = [s.strip() for s in _SENTENCE_RE.split(text) if 40 <= len(s.strip()) <= 400]
    statements = [s for s in sentences if not s.endswith("?")]
    scored = sorted(
        statements,
        key=lambda s: -sum(freq.get(w, 0) for w in re.findall(r"[a-zA-Z\-']+", s.lower())) / (len(s.split()) or 1),
    )
    key_ideas = dedupe_preserving_order(scored[:6])
    summary = " ".join(statements[:2]) if statements else text[:400].strip()

    # Capitalized multi-word phrases that repeat are likely proper nouns /
    # named concepts — the strongest heuristic signal we have.
    phrase_counts = Counter(
        p.strip() for p in _CAP_PHRASE_RE.findall(text)
        if " " in p and p.lower() not in _STOPWORDS
    )
    repeated_phrases = [
        name for name, count in phrase_counts.most_common(10)
        if count >= 2 and len(name) < 60
    ]
    entities = [Entity(name, "other") for name in repeated_phrases[:8]]

    # Concepts: repeated capitalized phrases first, then strong single terms
    # not already covered by a phrase.
    phrase_words = {w.lower() for p in repeated_phrases for w in p.split()}
    concepts = [Concept(p) for p in repeated_phrases[:5]]
    concepts += [
        Concept(term.title())
        for term in top_terms
        if freq[term] >= 3 and term not in phrase_words
    ][: 8 - len(concepts)]

    references = [
        Reference(url, url) for url in dedupe_preserving_order(_URL_IN_TEXT_RE.findall(text))[:10]
    ]

    questions = dedupe_preserving_order(
        s for s in sentences if s.endswith("?")
    )[:5]

    tags = dedupe_preserving_order(
        t for t in (normalize_tag(w) for w in top_terms[:4]) if t
    )

    return DocumentAnalysis(
        title=doc.title,
        summary=summary,
        key_ideas=key_ideas,
        concepts=concepts,
        entities=entities,
        claims=[],
        questions=questions,
        related_topics=[c.name for c in concepts[:4]],
        tags=tags,
        references=references,
        analyzer="heuristic",
    )
