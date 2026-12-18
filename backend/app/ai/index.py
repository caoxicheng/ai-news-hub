import hashlib

OLLAMA_MODEL = "qwen3-embedding:0.6b"
PATH = "/collections/news_qwen3_06b_v1"
VECTOR = {"size": 1024, "distance": "Cosine"}
BATCH_SIZE = 32


def document(row: dict) -> str:
    lead = row["content"].strip().split("\n\n", 1)[0]
    return f"{row['title']}。{lead}"


def metadata(row: dict) -> dict:
    return {
        "model": OLLAMA_MODEL,
        "category_id": row["category_id"],
        "sha256": hashlib.sha256(document(row).encode()).hexdigest(),
    }
