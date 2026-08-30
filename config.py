import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")

    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'app.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_FOLDER = str(BASE_DIR / "uploads")
    VECTOR_STORE_DIR = str(BASE_DIR / "vector_store")
    FAISS_INDEX_PATH = str(BASE_DIR / "vector_store" / "faiss.index")
    METADATA_PATH = str(BASE_DIR / "vector_store" / "metadata.json")

    MAX_CONTENT_LENGTH = 50 * 1024 * 1024

    ALLOWED_EXTENSIONS = {"pdf", "txt", "json"}

    EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "intfloat/multilingual-e5-base")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
    GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY", "")
    TOP_K = int(os.environ.get("TOP_K", 6))
    RELEVANCE_THRESHOLD = float(os.environ.get("RELEVANCE_THRESHOLD", 0.55))
    CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", 800))
    CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", 120))

    PRICE_PER_1K_INPUT_TOKENS = float(os.environ.get("PRICE_PER_1K_INPUT_TOKENS", 0.000075))
    PRICE_PER_1K_OUTPUT_TOKENS = float(os.environ.get("PRICE_PER_1K_OUTPUT_TOKENS", 0.0003))

    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
