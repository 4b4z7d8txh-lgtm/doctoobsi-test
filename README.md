# doc2obsidian

Convert **any document** into linked, Obsidian-ready Markdown knowledge notes.

`doc2obsidian` ingests a document, extracts its important ideas, concepts,
theories, entities, claims, and references, and produces a curated knowledge
pack: one **source note** plus **atomic concept notes**, all connected with
`[[wikilinks]]`, tags, and YAML frontmatter — ready to drop into an Obsidian
vault and integrate with a second-brain workflow.

## Supported inputs

| Format | How | Requires |
|---|---|---|
| TXT / Markdown | built-in | — |
| HTML files & web pages (URLs) | built-in parser | — |
| DOCX | built-in (OOXML) | — |
| EPUB | built-in | — |
| Email exports (.eml) | built-in | — |
| PDF | text layer via `pypdf` | `pip install 'doc2obsidian[pdf]'` |
| Scanned PDFs | OCR fallback | `pip install 'doc2obsidian[ocr]'` + tesseract & poppler |
| Images (png/jpg/tiff/…) | OCR | `pip install 'doc2obsidian[ocr]'` + tesseract |

If a PDF has no (or a sparse) text layer, OCR is applied automatically when the
`ocr` extra is installed.

## Install

```sh
pip install .            # core (stdlib-only)
pip install '.[all]'     # + Claude API, PDF, OCR support
```

## Usage

```sh
# One document into a vault folder
doc2obsidian paper.pdf -o ~/Vault/Inbox

# Multiple inputs, including a web page
doc2obsidian notes.docx https://example.com/article -o ./obsidian-notes

# Preview without writing files
doc2obsidian book.epub --dry-run

# Force the offline analyzer (no API calls)
doc2obsidian report.md --no-llm

# Require the Claude analyzer (fail instead of falling back)
doc2obsidian report.md --llm --model claude-opus-4-8
```

## How extraction works

The analysis step has two engines:

1. **Claude analyzer (recommended).** With the `anthropic` package installed
   and credentials available (`ANTHROPIC_API_KEY`, or an `ant auth login`
   profile), the document is sent to the Claude API (`claude-opus-4-8` by
   default) with a structured-output schema. Claude extracts key ideas,
   canonical concept names, theories/frameworks, named entities, important
   claims, open questions, related topics, tags, and references.
2. **Heuristic analyzer (offline fallback).** A pure-stdlib analyzer based on
   term frequency, sentence scoring, and repeated capitalized phrases. Used
   automatically when the LLM is unavailable, or explicitly via `--no-llm`.

The generated source note records which analyzer produced it (processing notes
are added as a warning callout when relevant).

## Output structure

For each document you get a main source note:

```md
---
title: Document Title
source_type: pdf
source_file: original.pdf
created: 2026-07-04
tags:
  - source
  - topic/example
aliases:
  - Alternate Title
---

# Document Title

## Overview
## Key Ideas
## Concepts            ← [[wikilinks]] with one-line explanations
## Theories and Frameworks
## Entities            ← People / Organizations / Places / …
## Important Claims    ← > [!note] callouts
## Questions and Gaps
## Related Notes
## Sources             ← standard Markdown links to external URLs
```

…and one atomic note per important concept or theory in `concepts/`:

```md
---
title: Concept A
tags:
  - concept
  - topic/example
---

# Concept A

## Definition
## Related Concepts
## Seen In            ← links back to every source note that mentions it
```

### Second-brain behavior

- **Canonical titles** — concept names are normalized so the same idea always
  links to the same note, across documents.
- **No duplicate concept notes** — if an atomic note already exists in the
  vault, it is *not* overwritten; the new source is appended to its
  `## Seen In` list instead.
- **Wikilinks for internal notes, Markdown links for external URLs.**
- **Obsidian-safe filenames and tags** out of the box.

## Library use

```python
from doc2obsidian import extract, analyze, generate_notes
from doc2obsidian.generate import write_notes

doc = extract("paper.pdf")
analysis = analyze(doc)                      # auto: Claude if available
notes = generate_notes(analysis, doc)        # {relative_path: markdown}
write_notes(notes, "/path/to/vault")
```

## Development

```sh
pip install pytest
python -m pytest tests/
```
