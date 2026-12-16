#!/usr/bin/env python3
"""
DocPulse-AI standalone document intelligence CLI.

100% self-contained local tool for multi-format text extraction, entity
extraction, compliance risk signal scanning, chunking, and BM25/keyword RAG
retrieval. Zero external API calls, zero database requirements.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# Ensure UTF-8 output on Windows consoles when printing extracted Unicode text.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".log",
    ".xml",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".html",
    ".htm",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}

# Deterministic regex patterns for zero-latency entity extraction.
DATE_RE = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
AMOUNT_RE = re.compile(
    r"(?:(?:USD|EUR|GBP|INR|CAD|AUD|SGD|Rs\.?)\s?[\d,]+(?:\.\d{1,2})?|"
    r"(?:₹|\$|€|£)\s?[\d,]+(?:\.\d{1,2})?(?:\s?(?:million|billion|k|M|B))?)",
    re.IGNORECASE,
)
PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s?%")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]?\d{3}[-.\s]?\d{4}(?!\w)"
)
URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)

# High-signal compliance & contract risk pre-scan patterns.
RISK_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "auto_renewal",
        "MEDIUM",
        re.compile(r"\b(auto[- ]?renew\w*|automatic(?:ally)?\s+renew\w*|evergreen)\b", re.I),
    ),
    (
        "indemnification",
        "HIGH",
        re.compile(r"\b(indemnif\w*|hold\s+harmless)\b", re.I),
    ),
    (
        "liability_limitation_or_waiver",
        "HIGH",
        re.compile(
            r"\b(limitation\s+of\s+liability|unlimited\s+liability|uncapped|"
            r"no\s+liability|not\s+be\s+liable|consequential\s+damages|"
            r"as[- ]is|without\s+warrant\w*)\b",
            re.I,
        ),
    ),
    (
        "termination_and_lock_in",
        "MEDIUM",
        re.compile(
            r"\b(terminat\w*\s+for\s+convenience|immediate\s+termination|"
            r"without\s+cause|non[- ]?cancellable|lock[- ]?in|early\s+termination\s+fee)\b",
            re.I,
        ),
    ),
    (
        "arbitration_and_governing_law",
        "MEDIUM",
        re.compile(
            r"\b(binding\s+arbitration|class\s+action\s+waiver|governing\s+law|"
            r"exclusive\s+jurisdiction|venue)\b",
            re.I,
        ),
    ),
    (
        "data_privacy_and_sharing",
        "HIGH",
        re.compile(
            r"\b(third[- ]?part(?:y|ies)|share\s+(?:your\s+)?(?:personal\s+)?data|"
            r"sell\s+(?:your\s+)?data|subprocessor\w*|cross[- ]?border|retention|"
            r"GDPR|CCPA|HIPAA|SOC\s?2|breach\s+notification)\b",
            re.I,
        ),
    ),
    (
        "ip_and_ownership",
        "HIGH",
        re.compile(
            r"\b(intellectual\s+property|work\s+made\s+for\s+hire|"
            r"irrevocable\s+license|royalty[- ]?free|perpetual\s+license|"
            r"assigns?\s+all\s+right\w*)\b",
            re.I,
        ),
    ),
    (
        "confidentiality_nda",
        "MEDIUM",
        re.compile(r"\b(confidential\s+information|non[- ]?disclosure|NDA|trade\s+secret)\b", re.I),
    ),
    (
        "penalties_and_late_fees",
        "MEDIUM",
        re.compile(
            r"\b(late\s+fee\w*|liquidated\s+damages|penalt\w*|interest\s+at\s+\d+|"
            r"overdue|default\s+interest)\b",
            re.I,
        ),
    ),
    (
        "unilateral_modification",
        "MEDIUM",
        re.compile(
            r"\b(modify\s+(?:these\s+)?terms\s+at\s+any\s+time|"
            r"sole\s+discretion|without\s+prior\s+notice)\b",
            re.I,
        ),
    ),
]

QUERY_TYPO_REPLACEMENTS = [
    (r"\bwhatis\b", "what is"),
    (r"\bwhois\b", "who is"),
    (r"\bwhereis\b", "where is"),
    (r"\bhowis\b", "how is"),
    (r"\bsummaryabout\b", "summary about"),
    (r"\bthesummary\b", "the summary"),
    (r"\bdocabout\b", "document about"),
    (r"\bdocumentabout\b", "document about"),
    (r"\bcompanyabout\b", "company about"),
    (r"\bwhatisthis\b", "what is this"),
    (r"\btellme\b", "tell me"),
    (r"\bgiveme\b", "give me"),
]

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "have", "how", "in", "is", "it", "its", "of", "on", "or", "that", "the",
    "this", "to", "was", "were", "what", "when", "where", "which", "who",
    "will", "with", "about", "does", "do", "can", "could", "would", "should",
}


@dataclass
class PageText:
    page: int
    text: str


@dataclass
class DocumentExtraction:
    filename: str
    path: str
    extension: str
    size_bytes: int
    extraction_method: str
    doc_type_hint: str
    page_count: int
    char_count: int
    word_count: int
    pages: list[PageText]
    warnings: list[str]

    @property
    def full_text(self) -> str:
        if len(self.pages) <= 1:
            return self.pages[0].text if self.pages else ""
        return "\n\n".join(f"[Page {p.page}]\n{p.text}" for p in self.pages if p.text.strip())


def guess_doc_type(text: str, filename: str = "") -> str:
    """Heuristic document type classifier; the agent refines this with full context."""
    t = f"{filename} {text[:8000]}".lower()
    scores = {
        "invoice": sum(
            1
            for k in ["invoice", "amount due", "bill to", "total due", "subtotal", "tax id", "po number"]
            if k in t
        ),
        "contract": sum(
            1
            for k in [
                "agreement",
                "terms and conditions",
                "privacy policy",
                "hereby",
                "clause",
                "indemnify",
                "governing law",
                "liability",
                "party",
            ]
            if k in t
        ),
        "resume": sum(
            1
            for k in ["experience", "education", "skills", "resume", "curriculum vitae", "linkedin.com", "github.com"]
            if k in t
        ),
        "report": sum(
            1
            for k in [
                "executive summary",
                "project report",
                "architecture",
                "methodology",
                "findings",
                "conclusion",
                "quarterly",
            ]
            if k in t
        ),
    }
    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_type if best_score > 0 else "other"


def _extract_pdf(path: Path) -> tuple[list[PageText], str, list[str]]:
    warnings: list[str] = []
    reader_cls = None
    method = "pypdf"
    try:
        from pypdf import PdfReader

        reader_cls = PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore

            reader_cls = PdfReader
            method = "PyPDF2"
        except ImportError as exc:
            raise RuntimeError(
                "Missing dependency 'pypdf' for PDF extraction. "
                "Install it with: pip install pypdf"
            ) from exc

    reader = reader_cls(str(path))
    pages: list[PageText] = []
    empty_pages = 0
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if not txt:
            empty_pages += 1
        pages.append(PageText(page=idx, text=txt))

    if pages and empty_pages == len(pages):
        warnings.append(
            "PDF contains no extractable text layer (likely scanned images). "
            "Convert pages to images and run OCR with pytesseract, or inspect visually."
        )
    elif empty_pages > 0:
        warnings.append(f"{empty_pages} of {len(pages)} PDF page(s) had no text layer.")

    return pages, method, warnings


def _extract_docx(path: Path) -> tuple[list[PageText], str, list[str]]:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency 'python-docx' for DOCX extraction. "
            "Install it with: pip install python-docx"
        ) from exc

    doc = Document(str(path))
    blocks: list[str] = []

    for p in doc.paragraphs:
        txt = p.text.strip()
        if txt:
            blocks.append(txt)

    for t_idx, table in enumerate(doc.tables, start=1):
        rows_text: list[str] = []
        for row in table.rows:
            cells = [re.sub(r"\s+", " ", cell.text.strip()) for cell in row.cells]
            if any(cells):
                rows_text.append(" | ".join(cells))
        if rows_text:
            blocks.append(f"[Table {t_idx}]\n" + "\n".join(rows_text))

    text = "\n\n".join(blocks)
    warnings = [] if text.strip() else ["DOCX file yielded no readable text."]
    return [PageText(page=1, text=text)], "python-docx", warnings


def _extract_image(path: Path) -> tuple[list[PageText], str, list[str]]:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency 'Pillow' for image OCR. "
            "Install with: pip install Pillow pytesseract"
        ) from exc

    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency 'pytesseract' for image OCR. "
            "Install with: pip install pytesseract (and ensure Tesseract OCR binary is on PATH)."
        ) from exc

    image = Image.open(path).convert("RGB")
    try:
        text = pytesseract.image_to_string(image).strip()
    except Exception as exc:
        raise RuntimeError(
            f"Tesseract OCR failed ({exc}). Ensure the Tesseract binary is installed and on PATH."
        ) from exc

    warnings = [] if text else ["OCR returned empty text for image."]
    return [PageText(page=1, text=text)], "pytesseract", warnings


def _extract_text_file(path: Path) -> tuple[list[PageText], str, list[str]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    warnings = [] if text.strip() else ["File is empty."]
    return [PageText(page=1, text=text)], "utf-8-text", warnings


def extract_document(file_path: str | Path) -> DocumentExtraction:
    """Extract text, metadata, and warnings from a supported document file."""
    path = Path(file_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if not path.is_file():
        raise ValueError(f"Path is not a file: {path}")

    ext = path.suffix.lower()
    size_bytes = path.stat().st_size

    if ext == ".pdf":
        pages, method, warnings = _extract_pdf(path)
    elif ext == ".docx":
        pages, method, warnings = _extract_docx(path)
    elif ext in IMAGE_EXTENSIONS:
        pages, method, warnings = _extract_image(path)
    elif ext in TEXT_EXTENSIONS or ext == "":
        pages, method, warnings = _extract_text_file(path)
    else:
        raise ValueError(
            f"Unsupported file extension '{ext}'. Supported: .pdf, .docx, "
            f"{', '.join(sorted(TEXT_EXTENSIONS))}, {', '.join(sorted(IMAGE_EXTENSIONS))}."
        )

    combined = "\n".join(p.text for p in pages if p.text)
    doc_type = guess_doc_type(combined, path.name)

    return DocumentExtraction(
        filename=path.name,
        path=str(path),
        extension=ext,
        size_bytes=size_bytes,
        extraction_method=method,
        doc_type_hint=doc_type,
        page_count=len(pages),
        char_count=len(combined),
        word_count=len(combined.split()),
        pages=pages,
        warnings=warnings,
    )


def extract_entities(text: str) -> dict[str, list[dict[str, Any]]]:
    """Extract deduplicated structured entities (dates, amounts, percentages, emails, phones, urls)."""
    if not text or not text.strip():
        return {k: [] for k in ["dates", "amounts", "percentages", "emails", "phones", "urls"]}

    patterns = {
        "dates": DATE_RE,
        "amounts": AMOUNT_RE,
        "percentages": PERCENT_RE,
        "emails": EMAIL_RE,
        "phones": PHONE_RE,
        "urls": URL_RE,
    }

    results: dict[str, list[dict[str, Any]]] = {}
    for category, pattern in patterns.items():
        counts: Counter[str] = Counter()
        first_order: list[str] = []
        for match in pattern.finditer(text):
            val = re.sub(r"\s+", " ", match.group(0).strip())
            if category == "urls":
                val = val.rstrip(".,;:")
            if not val:
                continue
            if val not in counts:
                first_order.append(val)
            counts[val] += 1

        results[category] = [{"value": val, "count": counts[val]} for val in first_order]

    return results


def scan_risk_signals(pages: list[PageText], max_per_category: int = 5) -> list[dict[str, Any]]:
    """Deterministic line-level scan for compliance, legal, and financial risk clauses."""
    findings: list[dict[str, Any]] = []
    category_counts: Counter[str] = Counter()

    for page_obj in pages:
        if not page_obj.text:
            continue
        lines = page_obj.text.splitlines()
        for line_idx, raw_line in enumerate(lines, start=1):
            line = re.sub(r"\s+", " ", raw_line.strip())
            if len(line) < 4:
                continue
            for category, severity, pattern in RISK_PATTERNS:
                if category_counts[category] >= max_per_category:
                    continue
                if pattern.search(line):
                    excerpt = line if len(line) <= 240 else line[:237] + "..."
                    findings.append(
                        {
                            "category": category,
                            "severity_hint": severity,
                            "page": page_obj.page,
                            "line": line_idx,
                            "excerpt": excerpt,
                        }
                    )
                    category_counts[category] += 1

    return findings


def chunk_pages(
    pages: list[PageText], chunk_size: int = 1200, overlap: int = 150
) -> list[dict[str, Any]]:
    """Split page-aware document text into overlapping chunks with page spans."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be > 0")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size")

    # Build a flat text buffer and track character ranges for each page.
    segments: list[tuple[int, int, int]] = []  # (start_idx, end_idx, page_num)
    parts: list[str] = []
    cursor = 0
    for p in pages:
        txt = p.text.strip()
        if not txt:
            continue
        if parts:
            parts.append("\n\n")
            cursor += 2
        start = cursor
        parts.append(txt)
        cursor += len(txt)
        segments.append((start, cursor, p.page))

    full_text = "".join(parts)
    if not full_text:
        return []

    chunks: list[dict[str, Any]] = []
    pos = 0
    chunk_id = 1
    step = chunk_size - overlap
    total_len = len(full_text)

    while pos < total_len:
        end = min(pos + chunk_size, total_len)
        # Prefer breaking on a whitespace boundary near the end when not at EOF.
        if end < total_len:
            ws = full_text.rfind(" ", pos + int(chunk_size * 0.7), end)
            if ws != -1 and ws > pos:
                end = ws

        slice_text = full_text[pos:end].strip()
        if slice_text:
            covered_pages = [
                pg for (s, e, pg) in segments if e > pos and s < end
            ]
            chunks.append(
                {
                    "chunk_id": chunk_id,
                    "page_start": min(covered_pages) if covered_pages else 1,
                    "page_end": max(covered_pages) if covered_pages else 1,
                    "char_count": len(slice_text),
                    "text": slice_text,
                }
            )
            chunk_id += 1

        if end >= total_len:
            break
        next_pos = end - overlap
        pos = next_pos if next_pos > pos else pos + step

    return chunks


def _normalize_query(query: str) -> str:
    q = query.lower()
    for pat, repl in QUERY_TYPO_REPLACEMENTS:
        q = re.sub(pat, repl, q)
    return q


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]


def search_chunks(
    chunks: list[dict[str, Any]], query: str, top_k: int = 5
) -> list[dict[str, Any]]:
    """Rank chunks with BM25 + exact-phrase boosting (pure Python stdlib)."""
    if not chunks:
        return []

    norm_q = _normalize_query(query)
    q_terms = _tokenize(norm_q)
    if not q_terms:
        q_terms = re.findall(r"[a-z0-9]+", norm_q)

    doc_tokens = [_tokenize(c["text"]) for c in chunks]
    n_docs = len(chunks)
    avg_dl = sum(len(dt) for dt in doc_tokens) / max(n_docs, 1)

    df: Counter[str] = Counter()
    for dt in doc_tokens:
        for term in set(dt):
            df[term] += 1

    k1 = 1.5
    b = 0.75
    scored: list[tuple[float, dict[str, Any]]] = []
    phrase = " ".join(q_terms) if len(q_terms) >= 2 else ""

    for chunk, dt in zip(chunks, doc_tokens):
        tf = Counter(dt)
        dl = len(dt)
        score = 0.0
        for term in q_terms:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            denom = freq + k1 * (1 - b + b * (dl / max(avg_dl, 1.0)))
            score += idf * (freq * (k1 + 1)) / denom

        if phrase and phrase in chunk["text"].lower():
            score += 2.0

        scored.append((score, chunk))

    scored.sort(key=lambda item: item[0], reverse=True)
    positive = [
        {**chunk, "score": round(score, 4)}
        for score, chunk in scored[:top_k]
        if score > 0
    ]
    if positive:
        return positive

    # Fallback: return leading chunks so the agent always gets context for high-level queries.
    return [{**c, "score": 0.0} for c in chunks[: min(top_k, len(chunks))]]


def _format_audit_markdown(payload: dict[str, Any]) -> str:
    meta = payload["metadata"]
    entities = payload["entities"]
    risks = payload["risk_signals"]
    lines = [
        f"# DocPulse-AI Pre-Audit Packet: {meta['filename']}",
        "",
        "## Document Metadata",
        f"- **Type Hint:** `{meta['doc_type_hint']}`",
        f"- **Pages:** {meta['page_count']} | **Words:** {meta['word_count']} | **Chars:** {meta['char_count']}",
        f"- **Extraction Method:** `{meta['extraction_method']}`",
    ]
    if meta["warnings"]:
        lines.append(f"- **Warnings:** {'; '.join(meta['warnings'])}")

    lines.extend(["", "## Extracted Entities"])
    has_entities = False
    for cat, items in entities.items():
        if items:
            has_entities = True
            preview = ", ".join(f"{it['value']} (x{it['count']})" if it["count"] > 1 else it["value"] for it in items[:15])
            lines.append(f"- **{cat.title()} ({len(items)}):** {preview}")
    if not has_entities:
        lines.append("- None detected by deterministic regex patterns.")

    lines.extend(["", "## Compliance & Risk Pre-Scan Signals"])
    if risks:
        for r in risks:
            lines.append(
                f"- **[{r['severity_hint']}] {r['category']}** (Page {r['page']}, Line {r['line']}): \"{r['excerpt']}\""
            )
    else:
        lines.append("- No keyword-level risk signals flagged; perform full semantic audit.")

    lines.extend(["", "## Document Text Preview"])
    if payload["truncated"]:
        lines.append(
            f"*(Document exceeds preview limit; showing head & tail. Use `search` or `chunk` to inspect middle sections.)*"
        )
    lines.append("")
    lines.append(payload["text_preview"])
    return "\n".join(lines)


def _cmd_extract(args: argparse.Namespace) -> int:
    doc = extract_document(args.file)
    full_text = doc.full_text
    truncated = False
    if args.max_chars and len(full_text) > args.max_chars:
        full_text = full_text[: args.max_chars] + "\n\n...[truncated; use `chunk` or `search` for full document]..."
        truncated = True

    if args.json:
        out = {
            "metadata": {
                "filename": doc.filename,
                "path": doc.path,
                "extension": doc.extension,
                "size_bytes": doc.size_bytes,
                "extraction_method": doc.extraction_method,
                "doc_type_hint": doc.doc_type_hint,
                "page_count": doc.page_count,
                "char_count": doc.char_count,
                "word_count": doc.word_count,
                "warnings": doc.warnings,
                "truncated": truncated,
            },
            "pages": [asdict(p) for p in doc.pages] if not args.max_chars else None,
            "text": full_text,
        }
        output_str = json.dumps(out, indent=2, ensure_ascii=False)
    else:
        header = (
            f"# {doc.filename}\n"
            f"Type hint: {doc.doc_type_hint} | Pages: {doc.page_count} | "
            f"Words: {doc.word_count} | Method: {doc.extraction_method}\n"
        )
        if doc.warnings:
            header += f"Warnings: {'; '.join(doc.warnings)}\n"
        output_str = header + "\n" + full_text

    if args.out:
        Path(args.out).write_text(output_str, encoding="utf-8")
        print(f"Wrote extracted output to {args.out}")
    else:
        print(output_str)
    return 0


def _cmd_entities(args: argparse.Namespace) -> int:
    doc = extract_document(args.file)
    entities = extract_entities(doc.full_text)
    if args.json:
        print(json.dumps({"filename": doc.filename, "entities": entities}, indent=2, ensure_ascii=False))
    else:
        print(f"# Entities in {doc.filename}")
        for cat, items in entities.items():
            print(f"\n## {cat.title()} ({len(items)})")
            if not items:
                print("- (none)")
            for it in items:
                suffix = f" (x{it['count']})" if it["count"] > 1 else ""
                print(f"- {it['value']}{suffix}")
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    doc = extract_document(args.file)
    full_text = doc.full_text
    entities = extract_entities(full_text)
    risk_signals = scan_risk_signals(doc.pages)

    max_chars = args.max_preview_chars
    truncated = len(full_text) > max_chars
    if truncated:
        half = max_chars // 2
        preview = (
            full_text[:half]
            + f"\n\n... [{len(full_text) - max_chars} chars omitted; use `search` or `chunk`] ...\n\n"
            + full_text[-half:]
        )
    else:
        preview = full_text

    payload = {
        "metadata": {
            "filename": doc.filename,
            "path": doc.path,
            "extension": doc.extension,
            "size_bytes": doc.size_bytes,
            "extraction_method": doc.extraction_method,
            "doc_type_hint": doc.doc_type_hint,
            "page_count": doc.page_count,
            "char_count": doc.char_count,
            "word_count": doc.word_count,
            "warnings": doc.warnings,
        },
        "entities": entities,
        "risk_signals": risk_signals,
        "truncated": truncated,
        "text_preview": preview,
    }

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(_format_audit_markdown(payload))
    return 0


def _cmd_chunk(args: argparse.Namespace) -> int:
    doc = extract_document(args.file)
    chunks = chunk_pages(doc.pages, chunk_size=args.chunk_size, overlap=args.overlap)
    if args.json:
        print(json.dumps({"filename": doc.filename, "chunk_count": len(chunks), "chunks": chunks}, indent=2, ensure_ascii=False))
    else:
        print(f"# {doc.filename} — {len(chunks)} chunk(s)\n")
        for c in chunks:
            pages_lbl = f"Page {c['page_start']}" if c["page_start"] == c["page_end"] else f"Pages {c['page_start']}-{c['page_end']}"
            print(f"## Chunk {c['chunk_id']} ({pages_lbl}, {c['char_count']} chars)\n{c['text']}\n")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    doc = extract_document(args.file)
    chunks = chunk_pages(doc.pages, chunk_size=args.chunk_size, overlap=args.overlap)
    hits = search_chunks(chunks, args.query, top_k=args.top_k)
    if args.json:
        print(json.dumps({"filename": doc.filename, "query": args.query, "hits": hits}, indent=2, ensure_ascii=False))
    else:
        print(f"# Search Results in {doc.filename} for: {args.query!r}\n")
        for idx, hit in enumerate(hits, start=1):
            pages_lbl = f"Page {hit['page_start']}" if hit["page_start"] == hit["page_end"] else f"Pages {hit['page_start']}-{hit['page_end']}"
            print(f"## Hit {idx} (Chunk {hit['chunk_id']}, {pages_lbl}, score={hit['score']})\n{hit['text']}\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docpulse",
        description="DocPulse-AI standalone local document intelligence CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ext = sub.add_parser("extract", help="Extract page-numbered text and metadata from a document.")
    p_ext.add_argument("file", help="Path to PDF, DOCX, TXT/MD/CSV/JSON, or image file.")
    p_ext.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_ext.add_argument("--max-chars", type=int, default=0, help="Truncate output text at N characters.")
    p_ext.add_argument("--out", help="Write extracted output to a file instead of stdout.")
    p_ext.set_defaults(func=_cmd_extract)

    p_ent = sub.add_parser("entities", help="Extract dates, amounts, percentages, emails, phones, and URLs.")
    p_ent.add_argument("file", help="Path to document.")
    p_ent.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_ent.set_defaults(func=_cmd_entities)

    p_aud = sub.add_parser("audit", help="Run pre-audit packet (metadata + entities + risk signals + text preview).")
    p_aud.add_argument("file", help="Path to document.")
    p_aud.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_aud.add_argument("--max-preview-chars", type=int, default=12000, help="Max text preview characters.")
    p_aud.set_defaults(func=_cmd_audit)

    p_chk = sub.add_parser("chunk", help="Split a document into overlapping page-aware chunks.")
    p_chk.add_argument("file", help="Path to document.")
    p_chk.add_argument("--chunk-size", type=int, default=1200, help="Characters per chunk.")
    p_chk.add_argument("--overlap", type=int, default=150, help="Character overlap between chunks.")
    p_chk.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_chk.set_defaults(func=_cmd_chunk)

    p_src = sub.add_parser("search", help="Search a document using BM25/keyword ranking over chunks.")
    p_src.add_argument("file", help="Path to document.")
    p_src.add_argument("query", help="Question or keywords to search for.")
    p_src.add_argument("--top-k", type=int, default=5, help="Number of top chunks to return.")
    p_src.add_argument("--chunk-size", type=int, default=1200, help="Characters per chunk.")
    p_src.add_argument("--overlap", type=int, default=150, help="Character overlap between chunks.")
    p_src.add_argument("--json", action="store_true", help="Output structured JSON.")
    p_src.set_defaults(func=_cmd_search)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
