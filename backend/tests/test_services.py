"""Unit tests for backend services (non-network, non-model tests)."""
import json
from unittest.mock import patch
import numpy as np


class TestChunkText:
    def test_empty(self):
        from app.services.embeddings import chunk_text
        assert chunk_text("") == []
        assert chunk_text(None) == []

    def test_short_text(self):
        from app.services.embeddings import chunk_text
        result = chunk_text("hello world", chunk_size=800)
        assert len(result) == 1
        assert result[0] == "hello world"

    def test_long_text_overlap(self):
        from app.services.embeddings import chunk_text
        text = "A" * 2000
        chunks = chunk_text(text, chunk_size=800, overlap=100)
        # Should have multiple overlapping chunks
        assert len(chunks) > 1
        # Each chunk <= chunk_size
        assert all(len(c) <= 800 for c in chunks)
        # Overlap exists
        assert chunks[0][-100:] == chunks[1][:100]


class TestCosineSim:
    def test_identical_vectors(self):
        from app.services.embeddings import _cosine_sim
        a = np.array([1.0, 0.0, 0.0])
        assert abs(_cosine_sim(a, a) - 1.0) < 1e-6

    def test_orthogonal_vectors(self):
        from app.services.embeddings import _cosine_sim
        a = np.array([1.0, 0.0])
        b = np.array([0.0, 1.0])
        assert abs(_cosine_sim(a, b)) < 1e-6

    def test_zero_vector(self):
        from app.services.embeddings import _cosine_sim
        a = np.array([1.0, 2.0])
        z = np.array([0.0, 0.0])
        assert _cosine_sim(a, z) == 0.0


class TestExtractEntitiesRegex:
    def test_dates(self):
        from app.services.entity_extraction import extract_entities
        # Mock NER pipeline to avoid loading models
        import app.services.entity_extraction as mod
        mod._ner_pipeline = lambda: None  # disable NER

        text = "Invoice date: 01/15/2024 and due by 2024-02-28"
        entities = extract_entities(text)
        dates = [e for e in entities if e["entity_type"] == "date"]
        assert len(dates) >= 2

    def test_amounts(self):
        from app.services.entity_extraction import extract_entities
        import app.services.entity_extraction as mod
        mod._ner_pipeline = lambda: None

        text = "Total: $1,500.00 plus Rs. 200"
        entities = extract_entities(text)
        amounts = [e for e in entities if e["entity_type"] == "amount"]
        assert len(amounts) >= 2

    def test_empty_text(self):
        from app.services.entity_extraction import extract_entities
        assert extract_entities("") == []
        assert extract_entities("   ") == []


class TestGuessDocType:
    def test_invoice(self):
        from app.services.ocr_pipeline import _guess_doc_type
        assert _guess_doc_type("Invoice #123, Amount Due: $500") == "invoice"

    def test_contract(self):
        from app.services.ocr_pipeline import _guess_doc_type
        assert _guess_doc_type("This agreement is hereby entered into by the party") == "contract"

    def test_resume(self):
        from app.services.ocr_pipeline import _guess_doc_type
        assert _guess_doc_type("Education: BS Computer Science, Skills: Python") == "resume"

    def test_fallback_report(self):
        from app.services.ocr_pipeline import _guess_doc_type
        assert _guess_doc_type("Random text about weather today") == "report"


class TestSafeJson:
    def test_valid_json(self):
        from app.services.gemini_service import _safe_json
        result = _safe_json('{"doc_type": "invoice", "summary": "test"}')
        assert result["doc_type"] == "invoice"

    def test_markdown_fenced(self):
        from app.services.gemini_service import _safe_json
        text = '```json\n{"doc_type": "contract", "summary": "test"}\n```'
        result = _safe_json(text)
        assert result["doc_type"] == "contract"

    def test_garbage_fallback(self):
        from app.services.gemini_service import _safe_json
        result = _safe_json("this is not json at all")
        assert result["doc_type"] == "other"
        assert "this is not json" in result["summary"]

    def test_preserves_json_word_and_prose_wrapped(self):
        from app.services.gemini_service import _safe_json
        text = 'Sure! Here is the output:\n```json\r\n{"doc_type": "report", "summary": "Exports json payloads"}\r\n```'
        result = _safe_json(text)
        assert result["doc_type"] == "report"
        assert result["summary"] == "Exports json payloads"


class TestOcrAndEmbeddingsRegressions:
    def test_ocr_image_and_layout_safe_when_models_absent(self, app):
        import io
        from PIL import Image
        from app.services import ocr_pipeline

        buf = io.BytesIO()
        Image.new("RGB", (32, 32), color="white").save(buf, format="PNG")
        img_bytes = buf.getvalue()

        with app.app_context():
            with patch.object(ocr_pipeline, "_get_trocr_pipeline", return_value=None):
                assert isinstance(ocr_pipeline._ocr_image(img_bytes), str)
            layout = ocr_pipeline.extract_layout(img_bytes, is_image=True)
            assert layout == {"tokens": [], "boxes": []}

    def test_docx_extracts_tables(self):
        import io
        from docx import Document as DocxDocument
        from app.services.ocr_pipeline import _extract_docx_text

        doc = DocxDocument()
        doc.add_paragraph("Header Paragraph")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Total Due"
        table.cell(0, 1).text = "$420.00"
        buf = io.BytesIO()
        doc.save(buf)

        text = _extract_docx_text(buf.getvalue())
        assert "Header Paragraph" in text
        assert "Total Due | $420.00" in text

    def test_top_k_chunks_handles_empty_vectors_and_stopwords(self):
        from types import SimpleNamespace
        from app.services import embeddings

        rows = [
            SimpleNamespace(chunk_text="what is the of in this", vector="[]"),
            SimpleNamespace(chunk_text="Indemnification clause applies to vendor.", vector="[]"),
        ]
        with patch.object(embeddings, "embed_query", return_value=np.array([1.0, 0.0])):
            hits = embeddings.top_k_chunks("what is the indemnification?", rows, k=1)
        assert hits == ["Indemnification clause applies to vendor."]

    def test_format_utc_aware_and_naive(self):
        from datetime import datetime, timezone
        from app.models import _format_utc

        naive = datetime(2026, 12, 16, 10, 0, 0)
        aware = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)
        assert _format_utc(naive) == "2026-12-16T10:00:00Z"
        assert _format_utc(aware) == "2026-12-16T10:00:00Z"
