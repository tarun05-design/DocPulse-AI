"""
Document OCR + layout extraction pipeline.

- PDFs with a text layer: extracted directly via PyPDF2 (fast path).
- DOCX files: extracted via python-docx.
- TXT files: read as UTF-8 text.
- Scanned PDFs / images: run through a Hugging Face TrOCR (or Donut) pipeline.
- Layout/structure (tables, key-value regions): LayoutLMv3, loaded lazily.

Models are loaded lazily and cached at module level so they are only pulled
into memory once per process, not once per request.
"""
import io
import json
import logging

from PIL import Image
try:
    from pypdf import PdfReader
except ImportError:
    from PyPDF2 import PdfReader
from flask import current_app

logger = logging.getLogger(__name__)

_trocr_pipeline = None
_layout_pipeline = None


def _get_trocr_pipeline():
    global _trocr_pipeline
    try:
        if current_app.config.get("DISABLE_HEAVY_MODELS", True):
            return None
    except Exception:
        pass
    if _trocr_pipeline is None:
        try:
            from transformers import pipeline
            model_name = current_app.config["HF_OCR_MODEL"]
            logger.info("Loading TrOCR model: %s", model_name)
            _trocr_pipeline = pipeline("image-to-text", model=model_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("TrOCR model unavailable: %s", exc)
            return None
    return _trocr_pipeline


def _get_layout_pipeline():
    global _layout_pipeline
    if _layout_pipeline is None:
        try:
            from transformers import AutoProcessor, AutoModelForTokenClassification
            model_name = current_app.config["HF_LAYOUT_MODEL"]
            logger.info("Loading LayoutLMv3 model: %s", model_name)
            processor = AutoProcessor.from_pretrained(model_name, apply_ocr=True)
            model = AutoModelForTokenClassification.from_pretrained(model_name)
            _layout_pipeline = (processor, model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LayoutLMv3 model unavailable: %s", exc)
            return None
    return _layout_pipeline


def _extract_pdf_details(file_bytes):
    reader = PdfReader(io.BytesIO(file_bytes))
    page_texts = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(page_texts).strip()
    layout = {
        "method": "pypdf",
        "page_count": len(page_texts),
        "pages": [
            {"page": idx, "char_count": len(pt.strip())}
            for idx, pt in enumerate(page_texts, start=1)
        ],
    }
    return text, layout


def _extract_pdf_text_layer(file_bytes):
    text, _layout = _extract_pdf_details(file_bytes)
    return text


def _extract_docx_details(file_bytes):
    """Extract text, layout counts, and structured table rows from a DOCX file."""
    try:
        from docx import Document
        doc = Document(io.BytesIO(file_bytes))
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        blocks = list(paragraphs)
        tables_data = []
        for t_idx, table in enumerate(doc.tables, start=1):
            rows_list = []
            for row in table.rows:
                cells = [" ".join(c.text.split()) for c in row.cells]
                if any(cells):
                    rows_list.append(cells)
                    blocks.append(" | ".join(cells))
            if rows_list:
                tables_data.append({"table_index": t_idx, "rows": rows_list})
        layout = {
            "method": "python-docx",
            "paragraph_count": len(paragraphs),
            "table_count": len(tables_data),
        }
        return "\n".join(blocks), layout, tables_data
    except Exception as exc:  # noqa: BLE001
        logger.warning("DOCX extraction failed: %s", exc)
        return "", {"method": "python-docx", "error": str(exc)}, []


def _extract_docx_text(file_bytes):
    """Extract text from paragraphs and tables in a DOCX file using python-docx."""
    text, _layout, _tables = _extract_docx_details(file_bytes)
    return text


def _extract_txt(file_bytes):
    """Read a plain text file."""
    try:
        return file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1", errors="replace")


def _ocr_image(file_bytes):
    try:
        image = Image.open(io.BytesIO(file_bytes)).convert("RGB")
        try:
            import pytesseract
            text = pytesseract.image_to_string(image).strip()
            if text:
                return text
        except Exception:
            pass

        ocr = _get_trocr_pipeline()
        if ocr is None:
            return ""
        result = ocr(image)
        # transformers pipeline returns [{"generated_text": "..."}]
        if isinstance(result, list) and result:
            return result[0].get("generated_text", "")
        return ""
    except Exception as exc:  # noqa: BLE001
        logger.exception("OCR image extraction failed: %s", exc)
        return ""


def extract_layout(file_bytes, is_image=True):
    """Structural & spatial layout extraction.
    When DISABLE_HEAVY_MODELS=false and LayoutLMv3 is installed, runs the
    LayoutLMv3 token-classification model on the image and returns tokens,
    bounding boxes, and predicted layout labels. Otherwise records basic image
    metadata without loading heavy PyTorch weights.
    """
    try:
        if not is_image:
            return {"tokens": [], "boxes": []}
        image = Image.open(io.BytesIO(file_bytes)).convert("RGB")
        width, height = image.size
        if current_app.config.get("DISABLE_HEAVY_MODELS", True):
            return {"method": "image_metadata", "width": width, "height": height, "tokens": [], "boxes": []}
        layout_pipe = _get_layout_pipeline()
        if layout_pipe is None:
            return {"method": "image_metadata", "width": width, "height": height, "tokens": [], "boxes": []}
        processor, model = layout_pipe
        encoding = processor(image, return_tensors="pt")
        try:
            import torch
            with torch.no_grad():
                outputs = model(**encoding)
        except ImportError:
            outputs = model(**encoding)
        tokens = processor.tokenizer.convert_ids_to_tokens(encoding["input_ids"][0])
        boxes = encoding["bbox"][0].tolist() if "bbox" in encoding else []
        if hasattr(outputs, "logits"):
            raw_pred = outputs.logits.argmax(-1)[0]
            pred_ids = raw_pred.tolist() if hasattr(raw_pred, "tolist") else list(raw_pred)
        else:
            pred_ids = []
        id2label = getattr(getattr(model, "config", None), "id2label", {}) or {}
        labels = [id2label.get(pid, str(pid)) for pid in pred_ids]
        return {
            "method": "layoutlmv3",
            "width": width,
            "height": height,
            "tokens": tokens,
            "boxes": boxes,
            "predicted_labels": labels,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("Layout extraction failed: %s", exc)
        return {"error": str(exc), "tokens": [], "boxes": []}


def process_document(file_bytes, filename):
    """
    Main entry point: given the raw bytes of an uploaded document, returns:
        {
          "raw_text": str,
          "layout_json": str,
          "tables_json": str,
          "doc_type_hint": str
        }
    """
    lower = filename.lower()
    is_pdf = lower.endswith(".pdf")
    is_docx = lower.endswith(".docx")
    is_txt = lower.endswith(".txt")

    raw_text = ""
    layout = {"tokens": [], "boxes": []}
    tables_data = []

    if is_pdf:
        raw_text, layout = _extract_pdf_details(file_bytes)
    elif is_docx:
        raw_text, layout, tables_data = _extract_docx_details(file_bytes)
    elif is_txt:
        raw_text = _extract_txt(file_bytes)
        layout = {"method": "plain-text", "line_count": len(raw_text.splitlines())}
    else:
        raw_text = _ocr_image(file_bytes)
        layout = extract_layout(file_bytes, is_image=True)

    doc_type_hint = _guess_doc_type(raw_text)

    return {
        "raw_text": raw_text,
        "layout_json": json.dumps(layout),
        "tables_json": json.dumps(tables_data),
        "doc_type_hint": doc_type_hint,
    }


def _guess_doc_type(text):
    """Cheap keyword heuristic; Gemini refines this later with full reasoning."""
    t = text.lower()
    if any(k in t for k in ["invoice", "amount due", "bill to", "total due"]):
        return "invoice"
    if any(k in t for k in ["agreement", "party", "hereby", "clause", "terms and conditions"]):
        return "contract"
    if any(k in t for k in ["project documentation", "project report", "system architecture", "project description"]):
        return "report"
    if any(k in t for k in ["experience", "education", "skills", "resume", "cv", "curriculum vitae"]):
        return "resume"
    return "report"
