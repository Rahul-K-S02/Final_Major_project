"""
GeneRisk — Vector Store (Qdrant Cloud)
========================================
Replaces the old local ChromaDB persist-directory setup. Uses Qdrant's
built-in `fastembed` integration (ONNX-based, ~80MB model, CPU-only) so
this runs comfortably inside Render's free 512MB web service — a full
sentence-transformers + torch + chromadb stack would not fit.

Free tier: https://qdrant.tech/pricing  (1GB RAM / 4GB disk, forever free)
"""
import os
from dotenv import load_dotenv

load_dotenv()

QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "generisk_knowledge")
EMBED_MODEL = "BAAI/bge-small-en-v1.5"  # ~130MB, fastembed/ONNX, 384-dim
FASTEMBED_CACHE_PATH = os.getenv("FASTEMBED_CACHE_PATH")

_client = None


def qdrant_configured() -> bool:
    return bool(QDRANT_URL and QDRANT_API_KEY)


def get_client():
    global _client
    if _client is None:
        if not qdrant_configured():
            raise RuntimeError(
                "QDRANT_URL / QDRANT_API_KEY not set. "
                "Create a free cluster at https://cloud.qdrant.io and run "
                "scripts/setup_qdrant_collection.py"
            )
        from qdrant_client import QdrantClient
        _client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)
        _client.set_model(EMBED_MODEL, cache_dir=FASTEMBED_CACHE_PATH)
    return _client


def ensure_collection():
    """Create the collection if it doesn't already exist."""
    client = get_client()
    existing = [c.name for c in client.get_collections().collections]
    if QDRANT_COLLECTION not in existing:
        client.create_collection(
            collection_name=QDRANT_COLLECTION,
            vectors_config=client.get_fastembed_vector_params(),
        )
        print(f"[Qdrant] Created collection '{QDRANT_COLLECTION}'")


def upsert_documents(documents: list[str], metadata: list[dict], ids: list[int] = None):
    """Embed + upsert a batch of documents. Uses fastembed under the hood."""
    client = get_client()
    ensure_collection()
    client.add(
        collection_name=QDRANT_COLLECTION,
        documents=documents,
        metadata=metadata,
        ids=ids,
    )


def search(query: str, k: int = 3) -> list[str]:
    """Return the top-k most relevant document texts for a query."""
    client = get_client()
    hits = client.query(collection_name=QDRANT_COLLECTION, query_text=query, limit=k)
    return [h.document for h in hits]
