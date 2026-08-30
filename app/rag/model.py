import threading

_model = None
_model_name = None
_load_lock = threading.Lock()


def get_embedding_model(model_name: str):
    global _model, _model_name
    if _model is not None and _model_name == model_name:
        return _model
    with _load_lock:
        if _model is not None and _model_name == model_name:
            return _model
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(model_name)
        _model_name = model_name
        return _model
