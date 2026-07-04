import os
import zipfile

import pytest

from doc2obsidian.ingest import IngestError, extract, html_to_text


def test_extract_txt(tmp_path):
    p = tmp_path / "my-research_notes.txt"
    p.write_text("Some plain text about learning systems.")
    doc = extract(str(p))
    assert doc.source_type == "txt"
    assert "learning systems" in doc.text
    assert doc.title == "My Research Notes"


def test_extract_markdown_title(tmp_path):
    p = tmp_path / "notes.md"
    p.write_text("# Building a Second Brain\n\nCapture, organize, distill, express.")
    doc = extract(str(p))
    assert doc.source_type == "md"
    assert doc.title == "Building a Second Brain"


def test_extract_html(tmp_path):
    html = """<html><head><title>Zettelkasten Method</title>
    <style>body{color:red}</style></head>
    <body><script>ignore()</script><h1>Zettelkasten</h1>
    <p>Atomic notes linked together.</p></body></html>"""
    p = tmp_path / "page.html"
    p.write_text(html)
    doc = extract(str(p))
    assert doc.title == "Zettelkasten Method"
    assert "Atomic notes linked together." in doc.text
    assert "ignore()" not in doc.text
    assert "color:red" not in doc.text


def test_html_to_text_handles_broken_markup():
    text, title = html_to_text("<p>hello <b>world")
    assert "hello" in text and "world" in text
    assert title is None


def test_extract_docx(tmp_path):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document_xml = f"""<?xml version="1.0"?>
    <w:document xmlns:w="{ns}"><w:body>
      <w:p><w:r><w:t>First paragraph about spaced repetition.</w:t></w:r></w:p>
      <w:p><w:r><w:t>Second </w:t></w:r><w:r><w:t>paragraph.</w:t></w:r></w:p>
    </w:body></w:document>"""
    p = tmp_path / "memo.docx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("word/document.xml", document_xml)
    doc = extract(str(p))
    assert doc.source_type == "docx"
    assert "spaced repetition" in doc.text
    assert "Second paragraph." in doc.text


def test_extract_epub(tmp_path):
    p = tmp_path / "book.epub"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>How to Take Smart Notes</dc:title></metadata></package>",
        )
        zf.writestr("ch1.xhtml", "<html><body><p>Writing is thinking.</p></body></html>")
    doc = extract(str(p))
    assert doc.source_type == "epub"
    assert doc.title == "How to Take Smart Notes"
    assert "Writing is thinking." in doc.text


def test_extract_eml(tmp_path):
    p = tmp_path / "mail.eml"
    p.write_text(
        "From: alice@example.com\nTo: bob@example.com\n"
        "Subject: Quarterly Review Notes\n\nThe quarterly numbers look strong.\n"
    )
    doc = extract(str(p))
    assert doc.source_type == "eml"
    assert doc.title == "Quarterly Review Notes"
    assert "quarterly numbers" in doc.text


def test_missing_file():
    with pytest.raises(IngestError):
        extract("/nonexistent/file.txt")
