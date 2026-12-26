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
            assert layout == {
                "method": "image_metadata",
                "width": 32,
                "height": 32,
                "tokens": [],
                "boxes": [],
            }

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

    def test_gemini_dense_vector_rag_pipeline(self, app):
        from types import SimpleNamespace
        import google.generativeai as genai
        from app.services import embeddings

        def fake_embed_content(**kwargs):
            content = kwargs["content"]
            if isinstance(content, list):
                return {
                    "embedding": [
                        [0.0, 1.0, 0.0],  # chunk 0: unrelated
                        [0.98, 0.02, 0.0],  # chunk 1: closest to query
                    ]
                }
            return {"embedding": [1.0, 0.0, 0.0]}

        with app.app_context():
            app.config["GEMINI_API_KEY"] = "test-api-key-12345"
            try:
                with patch.object(genai, "configure"), patch.object(genai, "embed_content", side_effect=fake_embed_content):
                    paired = embeddings.embed_chunks(["Weather report", "Contract indemnity cap"])
                    assert len(paired) == 2
                    assert json.loads(paired[0][1]) == [0.0, 1.0, 0.0]
                    rows = [SimpleNamespace(chunk_text=c, vector=v) for c, v in paired]
                    hits = embeddings.top_k_chunks("liability cap", rows, k=1)
                    assert hits == ["Contract indemnity cap"]
            finally:
                app.config["GEMINI_API_KEY"] = ""

    def test_extract_layout_runs_model_when_enabled(self, app):
        import io
        from types import SimpleNamespace
        from PIL import Image
        from app.services import ocr_pipeline

        buf = io.BytesIO()
        Image.new("RGB", (32, 32), color="white").save(buf, format="PNG")

        class FakeTensor:
            def __init__(self, data):
                self._data = data

            def __getitem__(self, idx):
                return self._data[idx]

            def argmax(self, _dim):
                return FakeTensor([FakeTensor(self._data[0])])

            def tolist(self):
                return self._data

        class FakeProcessor:
            tokenizer = SimpleNamespace(convert_ids_to_tokens=lambda ids: ["Invoice", "$50"])

            def __call__(self, _img, return_tensors=None):
                return {"input_ids": [[1, 2]], "bbox": [FakeTensor([[0, 0, 10, 10], [12, 0, 20, 10]])]}

        called = {"count": 0}

        class FakeModel:
            config = SimpleNamespace(id2label={0: "O", 1: "B-TOTAL"})

            def __call__(self, **_kwargs):
                called["count"] += 1
                return SimpleNamespace(logits=FakeTensor([[0, 1]]))

        with app.app_context():
            app.config["DISABLE_HEAVY_MODELS"] = False
            try:
                with patch.object(ocr_pipeline, "_get_layout_pipeline", return_value=(FakeProcessor(), FakeModel())):
                    res = ocr_pipeline.extract_layout(buf.getvalue(), is_image=True)
                assert called["count"] == 1
                assert res["method"] == "layoutlmv3"
                assert res["tokens"] == ["Invoice", "$50"]
                assert res["predicted_labels"] == ["O", "B-TOTAL"]
            finally:
                app.config["DISABLE_HEAVY_MODELS"] = True

    def test_process_document_docx_populates_tables_and_layout(self):
        import io
        from docx import Document as DocxDocument
        from app.services.ocr_pipeline import process_document

        doc = DocxDocument()
        doc.add_paragraph("Quarterly Revenue Report")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Q4"
        table.cell(0, 1).text = "$1.2M"
        buf = io.BytesIO()
        doc.save(buf)

        out = process_document(buf.getvalue(), "q4_report.docx")
        tables = json.loads(out["tables_json"])
        layout = json.loads(out["layout_json"])
        assert tables[0]["rows"] == [["Q4", "$1.2M"]]
        assert layout["method"] == "python-docx"
        assert layout["table_count"] == 1
