from doc2obsidian.analyze import analyze
from doc2obsidian.models import ExtractedDocument

SAMPLE = """
The Zettelkasten method is a system of note-taking developed by Niklas Luhmann.
Niklas Luhmann used the Zettelkasten method to write more than seventy books.
Atomic notes capture one idea each, and links between notes create a network of
knowledge. The Zettelkasten method rewards consistent linking between notes.
Does the Zettelkasten method work for collaborative teams?
See https://zettelkasten.de for more background on the method.
"""


def test_heuristic_analyzer_basics():
    doc = ExtractedDocument(text=SAMPLE, title="Zettelkasten Overview",
                            source_type="txt", source_name="zk.txt")
    analysis = analyze(doc, use_llm=False)

    assert analysis.analyzer == "heuristic"
    assert analysis.title == "Zettelkasten Overview"
    assert analysis.summary
    assert analysis.key_ideas
    assert any("zettelkasten" in c.name.lower() for c in analysis.concepts)
    assert any("Niklas Luhmann" in e.name for e in analysis.entities)
    assert any(q.endswith("?") for q in analysis.questions)
    assert any("zettelkasten.de" in r.url for r in analysis.references)
    assert analysis.tags  # topic tags derived from frequent terms


def _analyze_module():
    # `from .analyze import analyze` in __init__ shadows the submodule name,
    # so fetch the module explicitly.
    import importlib

    return importlib.import_module("doc2obsidian.analyze")


def test_llm_required_but_unavailable_raises(monkeypatch):
    # With no importable/authenticated client, --llm must fail loudly.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    doc = ExtractedDocument(text=SAMPLE, title="ZK", source_type="txt", source_name="zk.txt")
    az = _analyze_module()

    def boom(doc, model):
        raise az._LLMUnavailable("no credentials")

    monkeypatch.setattr(az, "_analyze_llm", boom)
    try:
        az.analyze(doc, use_llm=True)
        assert False, "expected RuntimeError"
    except RuntimeError:
        pass


def test_auto_mode_falls_back(monkeypatch):
    az = _analyze_module()

    def boom(doc, model):
        raise az._LLMUnavailable("no credentials")

    monkeypatch.setattr(az, "_analyze_llm", boom)
    doc = ExtractedDocument(text=SAMPLE, title="ZK", source_type="txt", source_name="zk.txt")
    analysis = az.analyze(doc)  # auto mode
    assert analysis.analyzer == "heuristic"
    assert any("LLM analyzer unavailable" in w for w in doc.warnings)
