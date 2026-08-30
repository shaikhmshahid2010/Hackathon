"""
FAISS index load/save + thread-safety wrapper. A single process-wide
threading.Lock guards every read (search) and write (add/rebuild) so
concurrent ingestion and querying from multiple users is safe.
"""
import json
import os
import threading

import faiss
import numpy as np

_lock = threading.Lock()
_index = None
_metadata = None
_dimension = None


def _load_from_disk(app_config):
    global _index, _metadata, _dimension
    index_path = app_config["FAISS_INDEX_PATH"]
    meta_path = app_config["METADATA_PATH"]

    if os.path.exists(index_path) and os.path.exists(meta_path):
        _index = faiss.read_index(index_path)
        with open(meta_path, "r", encoding="utf-8") as f:
            _metadata = json.load(f)
        _dimension = _index.d
    else:
        _index = None
        _metadata = []
        _dimension = None


def _ensure_loaded(app_config):
    if _metadata is None:
        _load_from_disk(app_config)


def _save_to_disk(app_config):
    index_path = app_config["FAISS_INDEX_PATH"]
    meta_path = app_config["METADATA_PATH"]
    if _index is not None:
        faiss.write_index(_index, index_path)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(_metadata, f)


def add_vectors(app_config, vectors: np.ndarray, records: list):
    global _index, _metadata, _dimension
    with _lock:
        _ensure_loaded(app_config)
        if _index is None:
            _dimension = vectors.shape[1]
            _index = faiss.IndexFlatIP(_dimension)
        _index.add(vectors.astype("float32"))
        _metadata.extend(records)
        _save_to_disk(app_config)
    return len(records)


def search(app_config, query_vector: np.ndarray, top_k: int):
    with _lock:
        _ensure_loaded(app_config)
        if _index is None or _index.ntotal == 0 or not _metadata:
            return []
        q = query_vector.reshape(1, -1).astype("float32")
        k = min(top_k, _index.ntotal, len(_metadata))
        scores, indices = _index.search(q, k)
        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1 or idx >= len(_metadata):
                continue
            results.append((float(score), _metadata[idx]))
        return results


def rebuild_index(app_config, vectors: np.ndarray, records: list):
    global _index, _metadata, _dimension
    with _lock:
        if not records:
            _index = None
            _metadata = []
            _dimension = None
            index_path = app_config["FAISS_INDEX_PATH"]
            meta_path = app_config["METADATA_PATH"]
            if os.path.exists(index_path):
                os.remove(index_path)
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump([], f)
            return
        _dimension = vectors.shape[1]
        _index = faiss.IndexFlatIP(_dimension)
        _index.add(vectors.astype("float32"))
        _metadata = records
        _save_to_disk(app_config)


def get_all_records(app_config):
    with _lock:
        _ensure_loaded(app_config)
        return list(_metadata) if _metadata else []
