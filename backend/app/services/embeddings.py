"""
Chunking + dense vector embeddings for semantic RAG ("chat with document").

Embedding priority order:
  1. Local SentenceTransformer (all-MiniLM-L6-v2, 384-dim) when
     DISABLE_HEAVY_MODELS=false and optional ML extras (requirements-ml.txt)
     are installed.
  2. Google Gemini Embeddings API (models/gemini-embedding-001, 384-dim)
     when GEMINI_API_KEY is configured — zero extra RAM or PyTorch weight.
  3. Stopword-filtered keyword overlap fallback when completely offline
     without ML models or API credentials.
"""
import json
import logging

import numpy as np
from flask import current_app

logger = logging.getLogger(__name__)

_embedding_model = None
_model_load_failed = False

GEMINI_EMBED_FALLBACKS = ["models/gemini-embedding-001", "models/gemini-embedding-2"]
GEMINI_EMBED_TIMEOUT = 12
GEMINI_BATCH_SIZE = 50


def _get_model():
    global _embedding_model, _model_load_failed
    try:
        if current_app.config.get("DISABLE_HEAVY_MODELS", True):
            return None
    except Exception:
        return None
    if _model_load_failed:
        return None
    if _embedding_model is None:
        try:
            from sentence_transformers import SentenceTransformer
            model_name = current_app.config["HF_EMBEDDING_MODEL"]
            logger.info("Loading embedding model: %s", model_name)
            _embedding_model = SentenceTransformer(model_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not load local SentenceTransformer: %s", exc)
            _model_load_failed = True
            return None
    return _embedding_model


def _embed_with_gemini(texts, task_type):
    """Encode one or more strings into dense float vectors using Gemini Embeddings API."""
    if not texts:
        return []
    try:
        api_key = (current_app.config.get("GEMINI_API_KEY") or "").strip()
        if len(api_key) < 5:
            return None
        primary = current_app.config.get("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001")
        dim = int(current_app.config.get("EMBEDDING_DIM", 384))
    except Exception:
        return None

    try:
        import google.generativeai as genai
        genai.configure(api_key=api_key, transport="rest")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gemini embedding client unavailable: %s", exc)
        return None

    candidates = [primary] + [m for m in GEMINI_EMBED_FALLBACKS if m != primary]
    for model_name in candidates:
        try:
            all_vecs = []
            for start in range(0, len(texts), GEMINI_BATCH_SIZE):
                batch = texts[start:start + GEMINI_BATCH_SIZE]
                res = genai.embed_content(
                    model=model_name,
                    content=batch if len(batch) > 1 else batch[0],
                    task_type=task_type,
                    output_dimensionality=dim,
                    request_options={"timeout": GEMINI_EMBED_TIMEOUT},
                )
                vecs = res.get("embedding", [])
                if vecs and isinstance(vecs[0], (int, float)):
                    vecs = [vecs]
                all_vecs.extend(vecs)
            if len(all_vecs) == len(texts):
                return all_vecs
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gemini embedding model '%s' failed (%s), trying fallback...", model_name, exc)
    return None


def chunk_text(text, chunk_size=800, overlap=100):
    """Simple sliding-window chunker over characters."""
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - overlap
    return chunks


def embed_chunks(chunks):
    """Returns list of (chunk_text, vector_json) using SentenceTransformer, Gemini Embeddings, or empty fallback."""
    if not chunks:
        return []
    model = _get_model()
    if model is not None:
        try:
            vectors = model.encode(chunks)
            return [(c, json.dumps(v.tolist())) for c, v in zip(chunks, vectors)]
        except Exception as exc:  # noqa: BLE001
            logger.warning("Local embedding encoding failed (%s) — trying Gemini embeddings", exc)

    gemini_vecs = _embed_with_gemini(chunks, task_type="retrieval_document")
    if gemini_vecs is not None:
        return [(c, json.dumps(v)) for c, v in zip(chunks, gemini_vecs)]

    logger.info("No embedding model/API available — storing chunk text for keyword search")
    return [(c, json.dumps([])) for c in chunks]


def embed_query(query):
    """Returns query vector (np.ndarray) or None if no embedding backend is available."""
    if not query or not query.strip():
        return None
    model = _get_model()
    if model is not None:
        try:
            return model.encode([query])[0]
        except Exception:  # noqa: BLE001
            pass

    gemini_vecs = _embed_with_gemini([query], task_type="retrieval_query")
    if gemini_vecs:
        return np.array(gemini_vecs[0], dtype=float)
    return None


def top_k_chunks(query, embedding_rows, k=4):
    """
    embedding_rows: list of Embedding model instances (with .chunk_text and .vector)
    Returns the k most relevant chunk texts by cosine vector similarity or keyword fallback.
    """
    if not embedding_rows:
        return []

    query_vec = embed_query(query)

    # Filter rows with matching-dimension vectors; fall back to keyword search if missing.
    if query_vec is not None:
        valid_rows = []
        vectors = []
        expected_dim = len(query_vec)
        for row in embedding_rows:
            try:
                vec = json.loads(row.vector)
            except Exception:
                vec = []
            if isinstance(vec, list) and len(vec) == expected_dim:
                valid_rows.append(row)
                vectors.append(vec)

        if valid_rows:
            try:
                matrix = np.array(vectors)
                query_norm = np.linalg.norm(query_vec)
                matrix_norms = np.linalg.norm(matrix, axis=1)

                denoms = query_norm * matrix_norms
                denoms[denoms == 0] = 1e-10  # avoid div zero

                sims = np.dot(matrix, query_vec) / denoms
                top_indices = np.argsort(sims)[::-1][:k]
                return [valid_rows[idx].chunk_text for idx in top_indices]
            except Exception as exc:  # noqa: BLE001
                logger.warning("Vector search failed (%s), falling back to keyword search", exc)

    import re
    stopwords = {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
        "have", "how", "in", "is", "it", "its", "of", "on", "or", "that", "the",
        "this", "to", "was", "were", "what", "when", "where", "which", "who",
        "will", "with", "about", "does", "do", "can", "could", "would", "should",
    }
    raw_words = re.findall(r"\w+", query.lower())
    query_words = {w for w in raw_words if len(w) > 1 and w not in stopwords} or set(raw_words)
    if query_words:
        scored = []
        for row in embedding_rows:
            chunk_words = set(re.findall(r"\w+", row.chunk_text.lower()))
            overlap = len(query_words.intersection(chunk_words))
            scored.append((overlap, row.chunk_text))
        scored.sort(key=lambda x: x[0], reverse=True)
        results = [text for score, text in scored[:k] if score > 0]
        if results:
            return results
    return [row.chunk_text for row in embedding_rows[:k]]


def _cosine_sim(a, b):
    denom = (np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)
