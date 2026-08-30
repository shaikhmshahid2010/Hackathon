"""
Ingestion pipeline supporting .pdf, .txt, .json — same as before. Also
exposes retrieve() which the assistant orchestrator calls for FAQ answers.
"""
import json
import time

import numpy as np
from pypdf import PdfReader

from app.rag import store
from app.rag.model import get_embedding_model


def extract_pdf_pages(file_path: str):
    reader = PdfReader(file_path)
    return [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, start=1)]


def extract_txt_pages(file_path: str):
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        return [(1, f.read())]


def _flatten_json(value, prefix=""):
    lines = []
    if isinstance(value, dict):
        for key, val in value.items():
            new_prefix = f"{prefix}.{key}" if prefix else str(key)
            lines.extend(_flatten_json(val, new_prefix))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            new_prefix = f"{prefix}[{i}]" if prefix else f"item {i}"
            if isinstance(item, (dict, list)):
                lines.extend(_flatten_json(item, new_prefix))
            else:
                lines.append(f"{new_prefix}: {item}")
        if not value:
            lines.append(f"{prefix}: (empty list)")
    else:
        lines.append(f"{prefix}: {value}" if prefix else str(value))
    return lines


def extract_json_pages(file_path: str):
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        data = json.load(f)
    return [(1, "\n".join(_flatten_json(data)))]


EXTRACTORS = {"pdf": extract_pdf_pages, "txt": extract_txt_pages, "json": extract_json_pages}


def extract_pages(file_path: str, file_type: str):
    extractor = EXTRACTORS.get(file_type)
    if extractor is None:
        raise ValueError(f"Unsupported file type for ingestion: {file_type}")
    return extractor(file_path)


def chunk_text(text: str, chunk_size: int, overlap: int):
    text = " ".join(text.split())
    if not text:
        return []
    chunks = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + chunk_size, n)
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        if end == n:
            break
        start = end - overlap
        if start < 0:
            start = 0
    return chunks


def ingest_document(app_config, document):
    started = time.time()
    pages = extract_pages(document.stored_path, document.file_type)
    page_count = len(pages)

    model = get_embedding_model(app_config["EMBEDDING_MODEL"])

    all_chunks, all_records = [], []
    for page_num, text in pages:
        for c in chunk_text(text, app_config["CHUNK_SIZE"], app_config["CHUNK_OVERLAP"]):
            all_chunks.append(f"passage: {c}")
            all_records.append(
                {"doc_id": document.id, "filename": document.filename, "page": page_num, "chunk_text": c}
            )

    chunk_count = len(all_chunks)
    if chunk_count > 0:
        embeddings = model.encode(all_chunks, normalize_embeddings=True, show_progress_bar=False)
        embeddings = np.asarray(embeddings, dtype="float32")
        store.add_vectors(app_config, embeddings, all_records)

    return {
        "page_count": page_count,
        "chunk_count": chunk_count,
        "duration_seconds": round(time.time() - started, 2),
    }


def retrieve(app_config, question: str, top_k: int):
    """Used by the assistant orchestrator for FAQ-type questions."""
    model = get_embedding_model(app_config["EMBEDDING_MODEL"])
    query_embedding = model.encode([f"query: {question}"], normalize_embeddings=True, show_progress_bar=False)
    query_vector = np.asarray(query_embedding[0], dtype="float32")
    return store.search(app_config, query_vector, top_k)
