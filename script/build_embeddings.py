"""Precompute Qwen embeddings for all chunks (compliant semantic retrieval).

The competition rule forbids NON-Qwen vectors. Qwen's own text-embedding-v3
is explicitly allowed. Embeddings are preprocessing infrastructure (like
chunking) — the retrieved content is original chunk text, not a precomputed
summary/FAQ. Embedding API tokens are separate from the answering (chat) token
budget that the scoring uses, so this is free w.r.t. TokenScore.

Output: processed_data/chunk_embeddings.npz with:
  - chunk_ids: list[str] aligned with embeddings rows
  - embeddings: float32 [N, 1024]
  - doc_ids: list[str] for filtering
"""

import json
import time
from typing import List

import numpy as np
import requests
from dotenv import load_dotenv
from loguru import logger

load_dotenv()
import os

API_BASE = os.getenv("QWEN_API_BASE")
API_KEY = os.getenv("QWEN_API_KEY")
MODEL = "text-embedding-v3"
DIM = 1024
BATCH = 10  # DashScope text-embedding-v3 caps batch at 10 inputs/call

CHUNKS_PATH = "processed_data/chunks_enhanced.json"
OUT_PATH = "processed_data/chunk_embeddings.npz"


def embed_batch(texts: List[str]) -> List[List[float]]:
    """Embed a batch of texts via Qwen, with retry."""
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": MODEL,
        "input": texts,
        "dimensions": DIM,
        "encoding_format": "float",
    }
    for attempt in range(4):
        try:
            r = requests.post(
                f"{API_BASE}/embeddings", headers=headers, json=payload, timeout=60
            )
            r.raise_for_status()
            data = r.json()["data"]
            # data is a list of {embedding, index}; sort by index to preserve order
            data.sort(key=lambda x: x["index"])
            return [d["embedding"] for d in data]
        except Exception as e:
            wait = 2 ** attempt
            logger.warning(f"embed batch failed (attempt {attempt+1}): {e}, retry {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"embed batch failed after retries: {texts[0][:40]}")


def main() -> None:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    chunks = json.load(open(CHUNKS_PATH, encoding="utf-8"))
    logger.info(f"Loaded {len(chunks)} chunks")

    chunk_ids = [c["chunk_id"] for c in chunks]
    doc_ids = [c["doc_id"] for c in chunks]
    contents = [c["content"] for c in chunks]

    all_emb = np.zeros((len(chunks), DIM), dtype=np.float32)

    # Build batches with their start index
    batches = []
    for i in range(0, len(contents), BATCH):
        batches.append((i, contents[i : i + BATCH]))

    t0 = time.time()
    done = 0
    # Parallel embedding (DashScope handles concurrency)
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(embed_batch, b): start for start, b in batches}
        for fut in as_completed(futures):
            start = futures[fut]
            embs = fut.result()
            all_emb[start : start + len(embs)] = embs
            done += 1
            if done % 50 == 0:
                elapsed = time.time() - t0
                pct = done / len(batches) * 100
                eta = (len(batches) - done) / (done / elapsed) if done else 0
                logger.info(f"Batch {done}/{len(batches)} ({pct:.0f}%) ETA {eta:.0f}s")

    # L2-normalize for cosine = dot product
    norms = np.linalg.norm(all_emb, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    all_emb = all_emb / norms

    np.savez(
        OUT_PATH,
        chunk_ids=np.array(chunk_ids, dtype=object),
        doc_ids=np.array(doc_ids, dtype=object),
        embeddings=all_emb,
    )
    logger.success(f"Saved {len(chunks)} embeddings ({all_emb.shape}) to {OUT_PATH}")


if __name__ == "__main__":
    main()
