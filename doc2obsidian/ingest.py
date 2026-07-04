"""Ingestion layer: detect the input type and extract plain text from it.

Core formats (TXT, Markdown, HTML, EML, DOCX, EPUB, web pages) need only the
standard library. PDF needs `pypdf`; images and scanned PDFs need the `ocr`
extra (pytesseract / Pillow / pdf2image). Missing optional dependencies raise
`IngestError` with an actionable message instead of failing cryptically.
"""

import email
import email.policy
import io
import os
import posixpath
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from typing import List, Optional, Tuple

from .models import ExtractedDocument


class IngestError(Exception):
    """Raised when a document cannot be ingested."""


_URL_RE = re.compile(r"^https?://", re.IGNORECASE)

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}


def extract(source: str) -> ExtractedDocument:
    """Extract text from a file path or URL."""
    if _URL_RE.match(source):
        return _extract_url(source)

    if not os.path.exists(source):
        raise IngestError(f"File not found: {source}")

    ext = os.path.splitext(source)[1].lower()
    name = os.path.basename(source)

    if ext == ".pdf":
        return _extract_pdf(source, name)
    if ext == ".docx":
        return _extract_docx(source, name)
    if ext == ".epub":
        return _extract_epub(source, name)
    if ext in {".html", ".htm", ".xhtml"}:
        return _extract_html_file(source, name)
    if ext == ".eml":
        return _extract_eml(source, name)
    if ext in _IMAGE_EXTS:
        return _extract_image(source, name)
    if ext in {".md", ".markdown"}:
        return _extract_text_file(source, name, "md")
    # Everything else: treat as plain text.
    return _extract_text_file(source, name, "txt")


# --------------------------------------------------------------------------- text / markdown

def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        data = f.read()
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_text_file(path: str, name: str, source_type: str) -> ExtractedDocument:
    text = _read_text(path)
    title = _title_from_markdown(text) or _title_from_filename(name)
    return ExtractedDocument(text=text, title=title, source_type=source_type, source_name=name)


def _title_from_markdown(text: str) -> Optional[str]:
    for line in text.splitlines()[:30]:
        m = re.match(r"^#\s+(.+)$", line.strip())
        if m:
            return m.group(1).strip()
    return None


def _title_from_filename(name: str) -> str:
    stem = os.path.splitext(os.path.basename(name))[0]
    return re.sub(r"[-_]+", " ", stem).strip().title() or "Untitled Document"


# --------------------------------------------------------------------------- HTML

class _HTMLTextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "head", "nav", "footer"}
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
              "section", "article", "blockquote", "pre", "ul", "ol", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.title_parts: List[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        if tag == "title":
            self._in_title = True
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif self._skip_depth == 0:
            self.parts.append(data)


def html_to_text(html: str) -> Tuple[str, Optional[str]]:
    """Return (text, title) extracted from an HTML string."""
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        pass  # salvage whatever was parsed before the error
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    title = "".join(parser.title_parts).strip() or None
    return text, title


def _extract_html_file(path: str, name: str) -> ExtractedDocument:
    text, title = html_to_text(_read_text(path))
    return ExtractedDocument(
        text=text, title=title or _title_from_filename(name),
        source_type="html", source_name=name,
    )


def _extract_url(url: str) -> ExtractedDocument:
    req = urllib.request.Request(url, headers={"User-Agent": "doc2obsidian/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            content_type = resp.headers.get("Content-Type", "")
            data = resp.read()
    except Exception as exc:
        raise IngestError(f"Could not fetch {url}: {exc}") from exc

    if "pdf" in content_type:
        return _extract_pdf_bytes(data, url)

    charset = "utf-8"
    m = re.search(r"charset=([\w\-]+)", content_type)
    if m:
        charset = m.group(1)
    html = data.decode(charset, errors="replace")
    text, title = html_to_text(html)
    return ExtractedDocument(
        text=text, title=title or url, source_type="url", source_name=url,
    )


# --------------------------------------------------------------------------- PDF

def _extract_pdf(path: str, name: str) -> ExtractedDocument:
    with open(path, "rb") as f:
        return _extract_pdf_bytes(f.read(), name)


def _extract_pdf_bytes(data: bytes, name: str) -> ExtractedDocument:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise IngestError(
            "PDF support requires pypdf. Install it with: pip install 'doc2obsidian[pdf]'"
        ) from exc

    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "") for page in reader.pages]
    text = "\n\n".join(pages).strip()
    warnings: List[str] = []

    # A near-empty extraction usually means a scanned/image-based PDF: try OCR.
    if len(text) < 40 * max(len(pages), 1):
        ocr_text = _ocr_pdf_bytes(data)
        if ocr_text:
            text = ocr_text
            warnings.append("Text layer was empty or sparse; used OCR.")
        elif not text:
            raise IngestError(
                f"No text could be extracted from {name}. It looks like a scanned PDF; "
                "install OCR support with: pip install 'doc2obsidian[ocr]' "
                "(requires the tesseract and poppler system packages)."
            )
        else:
            warnings.append(
                "Extracted text is sparse — this may be a partially scanned PDF. "
                "Install 'doc2obsidian[ocr]' for OCR support."
            )

    title = None
    meta = reader.metadata
    if meta and meta.title:
        title = str(meta.title).strip() or None
    return ExtractedDocument(
        text=text, title=title or _title_from_filename(name),
        source_type="pdf", source_name=os.path.basename(name) if os.path.sep in name else name,
        warnings=warnings,
    )


def _ocr_pdf_bytes(data: bytes) -> Optional[str]:
    try:
        import pytesseract
        from pdf2image import convert_from_bytes
    except ImportError:
        return None
    try:
        images = convert_from_bytes(data)
        return "\n\n".join(pytesseract.image_to_string(img) for img in images).strip() or None
    except Exception:
        return None


# --------------------------------------------------------------------------- images (OCR)

def _extract_image(path: str, name: str) -> ExtractedDocument:
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise IngestError(
            "Image OCR requires pytesseract and Pillow. "
            "Install them with: pip install 'doc2obsidian[ocr]' "
            "(requires the tesseract system package)."
        ) from exc
    try:
        text = pytesseract.image_to_string(Image.open(path)).strip()
    except Exception as exc:
        raise IngestError(f"OCR failed for {name}: {exc}") from exc
    if not text:
        raise IngestError(f"OCR produced no text for {name}.")
    return ExtractedDocument(
        text=text, title=_title_from_filename(name), source_type="image", source_name=name,
    )


# --------------------------------------------------------------------------- DOCX

_DOCX_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _extract_docx(path: str, name: str) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(path) as zf:
            xml_data = zf.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise IngestError(f"{name} is not a valid .docx file: {exc}") from exc

    root = ET.fromstring(xml_data)
    paragraphs: List[str] = []
    for para in root.iter(f"{{{_DOCX_NS['w']}}}p"):
        runs = [node.text or "" for node in para.iter(f"{{{_DOCX_NS['w']}}}t")]
        line = "".join(runs).strip()
        if line:
            paragraphs.append(line)
    text = "\n\n".join(paragraphs)
    if not text:
        raise IngestError(f"No text found in {name}.")
    return ExtractedDocument(
        text=text, title=_title_from_filename(name), source_type="docx", source_name=name,
    )


# --------------------------------------------------------------------------- EPUB

def _extract_epub(path: str, name: str) -> ExtractedDocument:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise IngestError(f"{name} is not a valid .epub file: {exc}") from exc

    with zf:
        title = _epub_title(zf)
        chapters: List[str] = []
        html_names = sorted(
            n for n in zf.namelist()
            if posixpath.splitext(n)[1].lower() in {".xhtml", ".html", ".htm"}
        )
        for chapter_name in html_names:
            html = zf.read(chapter_name).decode("utf-8", errors="replace")
            text, _ = html_to_text(html)
            if text:
                chapters.append(text)
    if not chapters:
        raise IngestError(f"No readable chapters found in {name}.")
    return ExtractedDocument(
        text="\n\n".join(chapters), title=title or _title_from_filename(name),
        source_type="epub", source_name=name,
    )


def _epub_title(zf: zipfile.ZipFile) -> Optional[str]:
    opf_names = [n for n in zf.namelist() if n.lower().endswith(".opf")]
    for opf_name in opf_names:
        try:
            root = ET.fromstring(zf.read(opf_name))
            for node in root.iter():
                if node.tag.endswith("}title") and node.text and node.text.strip():
                    return node.text.strip()
        except ET.ParseError:
            continue
    return None


# --------------------------------------------------------------------------- EML

def _extract_eml(path: str, name: str) -> ExtractedDocument:
    with open(path, "rb") as f:
        msg = email.message_from_binary_file(f, policy=email.policy.default)

    subject = str(msg.get("Subject", "")).strip()
    header_lines = [
        f"From: {msg.get('From', '')}",
        f"To: {msg.get('To', '')}",
        f"Date: {msg.get('Date', '')}",
        f"Subject: {subject}",
    ]

    body = ""
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is not None:
        content = part.get_content()
        if part.get_content_type() == "text/html":
            content, _ = html_to_text(content)
        body = content
    text = "\n".join(header_lines) + "\n\n" + body.strip()
    return ExtractedDocument(
        text=text, title=subject or _title_from_filename(name),
        source_type="eml", source_name=name,
    )
