"""Unit and integration tests for the standalone DocPulse-AI skill CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import docpulse  # noqa: E402


REPO_ROOT = Path(__file__).resolve().parents[3]
SAMPLE_PDF = REPO_ROOT / "samples" / "terms_and_conditions.pdf"


class TestExtractEntities:
    def test_extracts_all_supported_entity_types(self):
        text = (
            "Effective Date: 2026-01-15 (signed 01/20/2026 and Feb 10, 2026). "
            "Total fee is $1,500.00 plus Rs. 200 and 18% GST. "
            "Contact legal@example.com or +1 (555) 123-4567 at https://example.com/terms."
        )
        res = docpulse.extract_entities(text)
        assert len(res["dates"]) == 3
        assert any(item["value"] == "$1,500.00" for item in res["amounts"])
        assert any("200" in item["value"] for item in res["amounts"])
        assert any(item["value"] == "18%" for item in res["percentages"])
        assert res["emails"][0]["value"] == "legal@example.com"
        assert len(res["phones"]) == 1
        assert res["urls"][0]["value"] == "https://example.com/terms"

    def test_deduplicates_with_counts(self):
        res = docpulse.extract_entities("Pay $100 today and $100 next month.")
        assert res["amounts"] == [{"value": "$100", "count": 2}]

    def test_empty_text(self):
        res = docpulse.extract_entities("   ")
        assert all(v == [] for v in res.values())


class TestRiskSignals:
    def test_flags_high_and_medium_risks_with_page(self):
        pages = [
            docpulse.PageText(page=1, text="This subscription will automatically renew every year."),
            docpulse.PageText(page=2, text="Customer agrees to indemnify Provider against all claims."),
        ]
        signals = docpulse.scan_risk_signals(pages)
        cats = {s["category"]: s for s in signals}
        assert "auto_renewal" in cats
        assert cats["auto_renewal"]["page"] == 1
        assert "indemnification" in cats
        assert cats["indemnification"]["severity_hint"] == "HIGH"
        assert cats["indemnification"]["page"] == 2


class TestChunkAndSearch:
    def test_chunk_pages_tracks_page_spans_and_overlap(self):
        pages = [
            docpulse.PageText(page=1, text="Alpha " * 150),
            docpulse.PageText(page=2, text="Beta " * 150),
        ]
        chunks = docpulse.chunk_pages(pages, chunk_size=500, overlap=80)
        assert len(chunks) >= 3
        assert chunks[0]["page_start"] == 1
        assert chunks[-1]["page_end"] == 2

    def test_search_ranks_relevant_chunk_first(self):
        pages = [
            docpulse.PageText(page=1, text="General introduction about company history and office locations. " * 6),
            docpulse.PageText(page=2, text="Termination requires 60 days written notice prior to auto-renewal. " * 6),
            docpulse.PageText(page=3, text="Billing invoices are payable Net 30 in USD. " * 6),
        ]
        chunks = docpulse.chunk_pages(pages, chunk_size=260, overlap=30)
        hits = docpulse.search_chunks(chunks, "what is the termination notice period?", top_k=2)
        assert hits
        assert "termination" in hits[0]["text"].lower()
        assert 2 in range(hits[0]["page_start"], hits[0]["page_end"] + 1)
        assert hits[0]["score"] > 0

    def test_search_normalizes_concatenated_typos(self):
        pages = [
            docpulse.PageText(page=1, text="Summary about CloudCorp enterprise SLA."),
        ]
        chunks = docpulse.chunk_pages(pages, chunk_size=400, overlap=50)
        hits = docpulse.search_chunks(chunks, "whatis the summaryabout CloudCorp", top_k=1)
        assert len(hits) == 1


class TestCLICommands:
    def test_txt_extract_and_audit_json(self, tmp_path: Path, capsys):
        sample = tmp_path / "contract.txt"
        sample.write_text(
            "Service Agreement\n"
            "Effective Date: 2026-03-01\n"
            "Limitation of liability is capped at $5,000.\n"
            "This agreement will auto-renew unless cancelled 30 days in advance.\n",
            encoding="utf-8",
        )
        rc = docpulse.main(["audit", str(sample), "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["metadata"]["doc_type_hint"] == "contract"
        assert payload["entities"]["dates"][0]["value"] == "2026-03-01"
        assert any(r["category"] == "auto_renewal" for r in payload["risk_signals"])

    def test_docx_including_tables(self, tmp_path: Path):
        docx = pytest.importorskip("docx")
        doc_path = tmp_path / "invoice.docx"
        document = docx.Document()
        document.add_paragraph("Invoice #INV-42")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Item"
        table.cell(0, 1).text = "Amount"
        table.cell(1, 0).text = "Audit Fee"
        table.cell(1, 1).text = "$950.00"
        document.save(str(doc_path))

        extracted = docpulse.extract_document(doc_path)
        assert "Invoice #INV-42" in extracted.full_text
        assert "Audit Fee | $950.00" in extracted.full_text
        assert extracted.doc_type_hint == "invoice"

    @pytest.mark.skipif(not SAMPLE_PDF.exists(), reason="Sample PDF not present")
    def test_sample_pdf_extract_audit_search(self, capsys):
        rc = docpulse.main(["audit", str(SAMPLE_PDF), "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["metadata"]["page_count"] >= 1
        assert payload["metadata"]["char_count"] > 100

        rc_search = docpulse.main(["search", str(SAMPLE_PDF), "termination liability", "--top-k", "3", "--json"])
        assert rc_search == 0
        search_payload = json.loads(capsys.readouterr().out)
        assert len(search_payload["hits"]) >= 1

    def test_missing_file_returns_nonzero(self, capsys):
        rc = docpulse.main(["extract", "does_not_exist_12345.pdf"])
        assert rc == 1
        assert "File not found" in capsys.readouterr().err
