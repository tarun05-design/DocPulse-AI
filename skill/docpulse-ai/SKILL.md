---
name: docpulse-ai
description: >-
  Local, zero-API-key document intelligence toolkit for extracting text,
  auditing compliance risks, pulling structured entities, summarizing, and
  answering grounded questions over PDF, DOCX, TXT, Markdown, CSV, JSON, and
  image files. Use whenever a user asks to summarize, review, audit for legal or
  compliance red flags, extract dates/amounts/contacts, or ask questions about
  a document.
---

# DocPulse-AI

Transform unstructured documents (`.pdf`, `.docx`, `.txt`, `.md`, `.csv`, `.json`, and images `.png`/`.jpg`/`.tiff`/`.bmp`) into executive summaries, compliance risk audits, structured entities, and citation-grounded Q&A—100% locally on the user's machine with no external API keys.

## Quick Start & Dependencies

Core text formats (`.txt`, `.md`, `.csv`, `.json`, `.html`, `.xml`, `.yaml`) work with Python 3 standard library only.
Optional packages in [requirements.txt](./requirements.txt) enable rich formats:
- **PDFs**: `pypdf`
- **Word (`.docx`, including tables)**: `python-docx`
- **Scanned images**: `Pillow` + `pytesseract` (plus the Tesseract OCR binary on `PATH`)

If running [docpulse.py](./scripts/docpulse.py) reports a missing optional dependency, inform the user and offer to install only the needed package(s) (`pip install -r requirements.txt` or individual package) before retrying.

---

## Core Workflows

### 1. Document Summary, Risk Audit & Action Items
Use this workflow when the user asks to summarize, review, analyze, or check a document for risks, red flags, or compliance issues.

1. Run the pre-audit command:
   ```bash
   python scripts/docpulse.py audit "<file_path>"
   ```
   (Use `--json` if you need structured machine-readable output, or `--max-preview-chars 24000` for medium documents.)
2. Check `Warnings` in the output:
   - If the output indicates the document was **truncated**, do **not** guess what is in the omitted middle pages. Run `python scripts/docpulse.py chunk "<file_path>"` or targeted `search` queries for missing sections (e.g., `"termination"`, `"liability"`, `"indemnification"`, `"payment"`, `"privacy"`).
   - If a PDF has **no extractable text layer** (scanned PDF), tell the user clearly and suggest OCR or visual inspection rather than fabricating content.
3. Read [audit-rubrics.md](./references/audit-rubrics.md) for the detected document type (`contract`, `invoice`, `resume`, `report`, or `other`) and evaluate every flagged `risk_signals` hit plus any missing safeguards.
4. Format your final response following **Template A** in [output-templates.md](./references/output-templates.md).

### 2. Grounded Q&A (RAG Search Over Large Documents)
Use this workflow when the user asks specific questions about a document—especially multi-page PDFs or long contracts/reports.

1. Retrieve the top relevant page-numbered chunks using BM25/keyword search:
   ```bash
   python scripts/docpulse.py search "<file_path>" "<user_question>" --top-k 5
   ```
2. If the question touches multiple topics or terms (e.g., "Compare the termination notice and refund rules"), run 2–3 focused `search` queries with distinct keywords so nothing is missed.
3. Answer strictly from the retrieved excerpts following **Template B** in [output-templates.md](./references/output-templates.md), citing `[Page N]` for every claim. If the answer is not present in the document, state that explicitly.

### 3. Entity & Data Extraction
Use this workflow when the user wants dates, monetary amounts, percentages, emails, phone numbers, URLs, or clean plain text exported from a file.

- **Entities only**:
  ```bash
  python scripts/docpulse.py entities "<file_path>" --json
  ```
- **Full page-numbered text extraction**:
  ```bash
  python scripts/docpulse.py extract "<file_path>"
  ```
  (Add `--out extracted.txt` or `--json` when saving for downstream steps.)

---

## Quality & Grounding Rules

- **Quote and cite**: Every risk finding or factual claim must reference `[Page N]` (or `[Chunk N]`) and include a short verbatim quote where appropriate.
- **Verify invoice math**: For invoices, recompute line totals, taxes, discounts, and grand total explicitly and flag any discrepancy as **HIGH** severity.
- **No fabricated gaps**: Never infer absent clauses, dates, or figures; explicitly report missing information (e.g., unsigned signature blocks, missing governing law, or unscannable pages).
- **Local privacy**: Never send document contents to external endpoints unless the user explicitly asks you to.
