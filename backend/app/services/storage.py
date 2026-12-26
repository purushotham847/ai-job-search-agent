from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from app.config import settings

DocCategory = Literal["master", "resumes", "cover_letters", "evidence"]
ALLOWED_CATEGORIES = {"master", "resumes", "cover_letters", "evidence"}

SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_slug(text: str, max_len: int = 40) -> str:
    cleaned = SAFE_NAME_RE.sub("_", text.strip().lower()).strip("._-")
    return (cleaned or "item")[:max_len]


def save_bytes(category: DocCategory, filename: str, data: bytes) -> tuple[str, str]:
    """Save file bytes under data/documents/<category>/ and return (relative_key, safe_name)."""
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid category: {category}")
    settings.ensure_dirs()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    original = Path(filename).name
    stem = sanitize_slug(Path(original).stem)
    ext = Path(original).suffix.lower()[:12]
    safe_name = f"{stamp}_{stem}{ext}"
    target = (settings.documents_dir / category / safe_name).resolve()
    base = (settings.documents_dir / category).resolve()
    if base not in target.parents:
        raise ValueError("Resolved path escapes storage directory")
    target.write_bytes(data)
    return f"{category}/{safe_name}", safe_name


def resolve_doc_path(category: str, filename: str) -> Path:
    if category not in ALLOWED_CATEGORIES:
        raise ValueError("Invalid document category")
    safe = Path(filename).name
    if safe != filename or ".." in filename:
        raise ValueError("Invalid filename")
    base = (settings.documents_dir / category).resolve()
    target = (base / safe).resolve()
    if base not in target.parents or not target.is_file():
        raise FileNotFoundError("Document not found")
    return target


def resolve_relative_key(rel_key: str) -> Path | None:
    if not rel_key or "/" not in rel_key:
        return None
    category, filename = rel_key.split("/", 1)
    try:
        return resolve_doc_path(category, filename)
    except (ValueError, FileNotFoundError):
        return None


def _clean_extracted_text(text: str) -> str:
    if not text:
        return ""
    # Normalize common PDF ligatures & bullets
    replacements = {
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\u00a0": " ",
        "\r\n": "\n",
        "\r": "\n",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    # Collapse excessive blank lines while preserving section spacing
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def extract_text_from_file(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext in {".txt", ".md"}:
        return _clean_extracted_text(data.decode("utf-8", errors="ignore"))
    if ext == ".pdf":
        import io

        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for p in reader.pages:
            # Try layout extraction first for multi-column resumes, fall back cleanly.
            text = ""
            try:
                text = p.extract_text(extraction_mode="layout") or ""
            except Exception:
                text = p.extract_text() or ""
            if not text.strip():
                text = p.extract_text() or ""
            if text.strip():
                pages.append(text.strip())
        # Also pull embedded hyperlink URIs (common for LinkedIn/GitHub/Portfolio icons in PDFs!)
        links: list[str] = []
        for p in reader.pages:
            annots = p.get("/Annots") or []
            for annot_ref in annots:
                try:
                    annot = annot_ref.get_object()
                    action = annot.get("/A") or {}
                    uri = action.get("/URI")
                    if uri and isinstance(uri, str) and uri.startswith(("http://", "https://")):
                        if uri not in links:
                            links.append(uri)
                except Exception:
                    continue
        body = "\n\n".join(pages)
        if links:
            body += "\n\nExtracted Links:\n" + "\n".join(links)
        return _clean_extracted_text(body)
    if ext == ".docx":
        import io

        from docx import Document

        doc = Document(io.BytesIO(data))
        parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        # Include tables (two-column resumes frequently store contact info & skills in tables)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
                if cells:
                    deduped = list(dict.fromkeys(cells))
                    parts.append(" | ".join(deduped))
        # Extract hyperlinks from DOCX relationships
        try:
            links = [
                rel.target_ref
                for rel in doc.part.rels.values()
                if "hyperlink" in getattr(rel, "reltype", "")
                and isinstance(getattr(rel, "target_ref", None), str)
                and rel.target_ref.startswith(("http://", "https://"))
            ]
            if links:
                parts.append("\nExtracted Links:\n" + "\n".join(dict.fromkeys(links)))
        except Exception:
            pass
        return _clean_extracted_text("\n".join(parts))
    return ""
