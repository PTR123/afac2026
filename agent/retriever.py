"""Retriever for Financial Documents (semantic via Qwen embeddings + keyword fallback)"""

import json
import os
import re
from typing import Dict, List, Tuple, Optional
from loguru import logger
from pydantic import BaseModel

import jieba
import jieba.analyse
import numpy as np
import requests

# Initialize jieba (lazy on first use, but preload for speed)
jieba.initialize()


class Chunk(BaseModel):
    """Document chunk model"""
    doc_id: str
    chunk_id: str
    content: str
    start: int = 0
    metadata: Dict[str, str] = {}


class Retriever:
    """
    Keyword-based retriever for financial documents.

    No embedding required - uses:
    - Keyword matching
    - Number/ratio matching
    - Entity matching
    """

    def __init__(self, top_k: int = 3) -> None:
        """
        Initialize retriever.

        Args:
            top_k: Number of chunks to retrieve
        """
        self.top_k = top_k
        self.chunks: List[Chunk] = []
        # Semantic retrieval state (Qwen embeddings — compliant: Qwen vectors
        # are explicitly allowed; only non-Qwen vectors are forbidden)
        self.embeddings: Optional[np.ndarray] = None
        self._emb_dim: int = 1024
        self._qwen_key = os.getenv("QWEN_API_KEY")
        self._qwen_base = os.getenv(
            "QWEN_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        # BM25 sparse index state (hybrid retrieval branch). Built lazily on
        # first BM25 query. Complements Qwen semantic: catches exact
        # number/entity matches that dense vectors miss.
        self._bm25_ready: bool = False
        self._bm25_inv: Dict[str, Dict[int, int]] = {}
        self._bm25_idf: Dict[str, float] = {}
        self._bm25_len: List[int] = []
        self._bm25_N: int = 0
        self._bm25_avgdl: float = 1.0
        # Optional query expander (set by Solver when EXPAND_QUERY=true).
        # Called to produce reformulations for multi-query retrieval.
        self.query_expander = None
        logger.info(f"Retriever initialized: top_k={top_k}")

    def load_chunks(self, chunks_path: str) -> None:
        """
        Load chunked documents from JSON.

        Args:
            chunks_path: Path to chunks.json

        Raises:
            ValueError: If file not found or invalid
        """
        try:
            with open(chunks_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            self.chunks = [
                Chunk(
                    doc_id=item["doc_id"],
                    chunk_id=item["chunk_id"],
                    content=item["content"],
                    start=item.get("start", 0),
                    metadata=item.get("metadata", {})
                )
                for item in data
            ]

            logger.info(f"Loaded {len(self.chunks)} chunks from {chunks_path}")

            # Auto-load Qwen embeddings if precomputed (.npz alongside chunks)
            chunks_dir = os.path.dirname(chunks_path) or "."
            for cand in (
                chunks_path.replace(".json", "_embeddings.npz"),
                os.path.join(chunks_dir, "chunk_embeddings.npz"),
            ):
                if os.path.exists(cand):
                    self.load_embeddings(cand)
                    break

        except FileNotFoundError:
            logger.error(f"Chunks file not found: {chunks_path}")
            raise ValueError(f"File not found: {chunks_path}")
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON: {e}")
            raise ValueError(f"Invalid JSON: {e}")

    def extract_keywords(self, question: str) -> List[str]:
        """
        Extract meaningful keywords from a question using jieba.

        Combines:
        - jieba TextRank (top phrases by importance)
        - Number/percentage tokens (critical for financial QA)
        - Quoted entity names

        Args:
            question: Question text

        Returns:
            De-duplicated list of keywords
        """
        keywords: List[str] = []

        # 1. jieba TextRank — extracts important multi-char terms
        try:
            textrank_keywords = jieba.analyse.textrank(
                question, topK=15, withWeight=False
            )
            keywords.extend(textrank_keywords)
        except Exception as e:
            logger.debug(f"TextRank failed, falling back: {e}")

        # 2. Numbers / ratios / currency (critical in financial docs)
        number_pattern = r"\d+\.?\d*[%亿万元元倍倍个个%]+|\d+\.?\d*%"
        number_matches = re.findall(number_pattern, question)
        keywords.extend(number_matches)

        # 3. Quoted entity / product names (e.g. "平安智盈金生")
        # Matches text inside ASCII or curly quotes
        entity_matches = re.findall(r'["“”]([^"“”]{2,})["“”]', question)
        keywords.extend(entity_matches)

        # Filter: drop stop words and overly short tokens
        stop_words = {
            "的", "是", "在", "有", "和", "了", "不", "这", "那", "就",
            "以下", "以下哪些", "属于", "对于", "关于", "根据", "可以",
            "应当", "不得", "进行", "以及", "或者", "如果", "假设",
            "什么", "哪些", "正确", "错误", "计算", "结果",
        }
        filtered = [
            w for w in keywords
            if w and len(w) >= 2 and w not in stop_words
        ]

        # Dedupe preserving order
        seen = set()
        unique = [w for w in filtered if not (w in seen or seen.add(w))]

        logger.debug(f"Extracted keywords ({len(unique)}): {unique[:20]}")
        return unique

    def load_embeddings(self, path: str) -> None:
        """
        Load precomputed Qwen chunk embeddings.

        Embeddings must be aligned with self.chunks (same order). L2-normalized
        so cosine similarity = dot product. Enables semantic retrieval, which
        finds evidence that keyword matching misses (the dominant recall
        failure mode for financial QA).

        Compliant: these are Qwen-generated vectors (text-embedding-v3); the
        competition forbids only NON-Qwen vectors. Retrieved content is
        original chunk text, not a precomputed summary.

        Args:
            path: Path to the .npz file (chunk_ids, doc_ids, embeddings)
        """
        data = np.load(path, allow_pickle=True)
        emb = data["embeddings"].astype(np.float32)
        # Re-normalize defensively (in case storage introduced drift)
        norms = np.linalg.norm(emb, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self.embeddings = (emb / norms).astype(np.float32)
        self._emb_dim = self.embeddings.shape[1]
        # Sanity: embeddings must align with loaded chunks
        if self.embeddings.shape[0] != len(self.chunks):
            logger.warning(
                f"Embedding count {self.embeddings.shape[0]} != chunks "
                f"{len(self.chunks)}; semantic retrieval disabled"
            )
            self.embeddings = None
            return
        logger.info(
            f"Loaded {self.embeddings.shape[0]} Qwen embeddings "
            f"({self._emb_dim}d) for semantic retrieval"
        )

    def embed_query(self, text: str) -> Optional[np.ndarray]:
        """
        Embed a query string via Qwen text-embedding-v3 (L2-normalized).

        Args:
            text: Query text (question or question+option)

        Returns:
            Normalized embedding vector, or None on failure
        """
        if not self._qwen_key:
            return None
        headers = {
            "Authorization": f"Bearer {self._qwen_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": "text-embedding-v3",
            "input": [text[:8000]],  # cap input length
            "dimensions": self._emb_dim,
            "encoding_format": "float",
        }
        import time as _time
        for attempt in range(4):
            try:
                r = requests.post(
                    f"{self._qwen_base}/embeddings",
                    headers=headers,
                    json=payload,
                    timeout=30,
                )
                r.raise_for_status()
                vec = np.array(r.json()["data"][0]["embedding"], dtype=np.float32)
                n = np.linalg.norm(vec)
                if n > 0:
                    vec = vec / n
                return vec
            except Exception as e:
                if attempt < 3:
                    _time.sleep(2 ** attempt)
                else:
                    logger.warning(f"embed_query failed: {e}")
                    return None

    def _retrieve_semantic(
        self,
        question: str,
        doc_ids: Optional[List[str]],
        k: int,
        diverse: bool = True,
    ) -> List[Tuple[Chunk, float]]:
        """
        Semantic retrieval via cosine similarity (dot product of normalized
        vectors). Falls back to keyword retrieval if embedding unavailable.

        Args:
            question: Query text
            doc_ids: Optional doc filter
            k: Number of chunks
            diverse: If True, apply per-doc quota for cross-doc diversity.
                The hybrid path passes False to get raw ranks for RRF fusion
                (diversity is applied after fusion instead).

        Returns:
            List of (chunk, score) tuples
        """
        qvec = self.embed_query(question)
        if qvec is None:
            return self._retrieve_keyword(question, doc_ids, k)

        # Filter candidate indices by doc_ids
        if doc_ids:
            did_set = set(doc_ids)
            cand_idx = [i for i, c in enumerate(self.chunks) if c.doc_id in did_set]
        else:
            cand_idx = list(range(len(self.chunks)))

        if not cand_idx:
            return []

        cand_emb = self.embeddings[cand_idx]  # [M, D]
        scores = cand_emb @ qvec  # cosine (both normalized)

        # Cross-document diversity when multiple docs referenced
        multi = doc_ids and len(set(self.chunks[i].doc_id for i in cand_idx)) > 1
        if multi and diverse:
            order = np.argsort(-scores)
            return self._diverse_select(cand_idx, scores, order, doc_ids, k)

        order = np.argsort(-scores)[:k]
        return [(self.chunks[cand_idx[i]], float(scores[i])) for i in order]

    def _diverse_select(
        self,
        cand_idx: List[int],
        scores: np.ndarray,
        order: np.ndarray,
        doc_ids: List[str],
        k: int,
    ) -> List[Tuple[Chunk, float]]:
        """Per-document quota selection for cross-doc diversity (semantic)."""
        n_docs = len(set(self.chunks[i].doc_id for i in cand_idx))
        per_doc = max(1, k // n_docs + 1)
        by_doc: Dict[str, List[Tuple[int, float]]] = {}
        for i in order:
            did = self.chunks[cand_idx[i]].doc_id
            by_doc.setdefault(did, []).append((cand_idx[i], float(scores[i])))
        merged: List[Tuple[Chunk, float]] = []
        for did, items in by_doc.items():
            for ci, sc in items[:per_doc]:
                merged.append((self.chunks[ci], sc))
        merged.sort(key=lambda x: x[1], reverse=True)
        return merged[:k]

    # ---- Hybrid retrieval: BM25 sparse branch + RRF fusion ----
    #
    # The 49-pt config ran semantic OR keyword, never both. Financial QA needs
    # BOTH signals: dense vectors catch paraphrase/concept matches; BM25
    # catches exact numbers, ratios, and entity names (decisive for factual
    # questions). RRF fuses the two ranked lists using rank only — robust to
    # the incommensurable score scales (cosine in [0,1] vs BM25 in [0,inf))
    # and model-free (compliant: not a non-Qwen model in the rerank path).

    _BM25_STOP: set = {
        "的", "是", "在", "有", "和", "了", "不", "这", "那", "就", "与",
        "以下", "属于", "对于", "关于", "根据", "可以", "应当", "不得",
        "进行", "以及", "或者", "如果", "假设", "什么", "哪些", "正确",
        "错误", "计算", "结果", "为", "对", "由", "等", "其", "之", "及",
    }

    def _tokenize_for_bm25(self, text: str) -> List[str]:
        """Tokenize text for BM25 (must match index tokenization exactly).

        jieba.lcut tokens (len>=2, non-stop) plus explicit number/figure
        tokens — financial QA turns on exact numbers, which jieba may split,
        so they are added separately. Applied identically to chunks (index)
        and queries so BM25 term matching is consistent.

        Args:
            text: Input text (chunk content or query)

        Returns:
            List of term tokens
        """
        toks = [
            t for t in jieba.lcut(text)
            if t and len(t) >= 2 and t not in self._BM25_STOP
        ]
        for m in re.findall(r"\d+\.?\d*[%亿万元倍个]*|\d+\.?\d*%", text):
            if m and m not in toks:
                toks.append(m)
        return toks

    def _ensure_bm25_index(self) -> None:
        """Build the BM25 inverted index + IDF over all chunks (lazy, once).

        Computes per-term document frequency, IDF, and chunk token lengths.
        Global IDF (over the whole corpus) is standard BM25 practice even
        when a query is later filtered to specific docs.
        """
        if self._bm25_ready:
            return
        import math
        self._bm25_inv = {}
        self._bm25_len = []
        for idx, chunk in enumerate(self.chunks):
            toks = self._tokenize_for_bm25(chunk.content)
            self._bm25_len.append(len(toks))
            tf: Dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            for t, c in tf.items():
                self._bm25_inv.setdefault(t, {})[idx] = c
        n = len(self.chunks)
        self._bm25_N = n
        self._bm25_avgdl = (sum(self._bm25_len) / n) if n else 1.0
        self._bm25_idf = {}
        for t, postings in self._bm25_inv.items():
            df = len(postings)
            self._bm25_idf[t] = math.log((n - df + 0.5) / (df + 0.5) + 1)
        self._bm25_ready = True
        logger.info(
            f"BM25 index built: {n} chunks, {len(self._bm25_inv)} terms, "
            f"avgdl={self._bm25_avgdl:.0f}"
        )

    def _retrieve_bm25(
        self,
        question: str,
        doc_ids: Optional[List[str]],
        k: int,
        diverse: bool = True,
    ) -> List[Tuple[Chunk, float]]:
        """Sparse BM25 retrieval (IDF-weighted, k1=1.5, b=0.75).

        Complements semantic retrieval: rare terms (exact numbers, entity
        names) get high IDF and rank their chunks decisively — exactly the
        signal dense vectors miss.

        Args:
            question: Query text
            doc_ids: Optional doc filter
            k: Number of chunks
            diverse: If True, apply per-doc quota for cross-doc diversity

        Returns:
            List of (chunk, score) tuples, sorted by BM25 score desc
        """
        self._ensure_bm25_index()
        terms = self._tokenize_for_bm25(question)
        if not terms:
            return []
        did_set = set(doc_ids) if doc_ids else None
        k1, b = 1.5, 0.75
        cand: Dict[int, float] = {}
        for term in terms:
            postings = self._bm25_inv.get(term)
            if not postings:
                continue
            idf = self._bm25_idf.get(term, 0.0)
            for idx, tf in postings.items():
                if did_set and self.chunks[idx].doc_id not in did_set:
                    continue
                dl = self._bm25_len[idx] or 1
                denom = tf + k1 * (1 - b + b * dl / self._bm25_avgdl)
                cand[idx] = cand.get(idx, 0.0) + idf * (tf * (k1 + 1)) / denom
        if not cand:
            return []
        scored = [(self.chunks[i], s) for i, s in cand.items()]
        scored.sort(key=lambda x: x[1], reverse=True)
        if diverse and did_set and len(set(c.doc_id for c, _ in scored)) > 1:
            return self._diversity_on_scored(scored, k)
        return scored[:k]

    def _rrf_fuse_multi(
        self,
        lists: List[List[Tuple[Chunk, float]]],
        k_const: int = 60,
    ) -> List[Tuple[Chunk, float]]:
        """Reciprocal Rank Fusion over ANY number of ranked lists.

        score(d) = sum over all lists of 1/(k_const + rank_in_list(d)). Fuses
        dense+sparse for a single query (2 lists) OR multi-query hybrid
        (2 lists per query variant). Rank-only → robust to incommensurable
        scales; model-free → compliant.

        Args:
            lists: List of ranked (chunk, score) lists
            k_const: RRF constant (60 standard; RRF is insensitive to it)

        Returns:
            RRF-fused (chunk, score) list, sorted desc
        """
        scores: Dict[str, float] = {}
        chunk_by_id: Dict[str, Chunk] = {}
        for lst in lists:
            for rank, (chunk, _) in enumerate(lst, start=1):
                cid = chunk.chunk_id
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (k_const + rank)
                chunk_by_id[cid] = chunk
        fused = [(chunk_by_id[cid], s) for cid, s in scores.items()]
        fused.sort(key=lambda x: x[1], reverse=True)
        return fused

    def _diversity_on_scored(
        self,
        scored: List[Tuple[Chunk, float]],
        k: int,
    ) -> List[Tuple[Chunk, float]]:
        """Per-document quota on an already-sorted (chunk, score) list.

        Takes the top (k // n_docs + 1) from each referenced doc, re-ranks the
        combined pool, returns k. Guarantees every referenced doc contributes
        evidence. Used after RRF fusion in the hybrid path.

        Args:
            scored: Sorted (chunk, score) list
            k: Number of chunks to return

        Returns:
            Diverse top-k (chunk, score) list
        """
        n_docs = len(set(c.doc_id for c, _ in scored))
        if n_docs <= 1:
            return scored[:k]
        per_doc = max(1, k // n_docs + 1)
        by_doc: Dict[str, List[Tuple[Chunk, float]]] = {}
        for c, s in scored:
            by_doc.setdefault(c.doc_id, []).append((c, s))
        merged: List[Tuple[Chunk, float]] = []
        for items in by_doc.values():
            merged.extend(items[:per_doc])
        merged.sort(key=lambda x: x[1], reverse=True)
        return merged[:k]

    def _retrieve_keyword(
        self,
        question: str,
        doc_ids: Optional[List[str]],
        k: int,
    ) -> List[Tuple[Chunk, float]]:
        """Keyword retrieval fallback (used when embeddings unavailable)."""
        keywords = self.extract_keywords(question)
        candidate_chunks = self.chunks
        if doc_ids:
            candidate_chunks = [c for c in self.chunks if c.doc_id in doc_ids]
        if not candidate_chunks:
            return []
        if doc_ids and len(set(c.doc_id for c in candidate_chunks)) > 1:
            return self._retrieve_diverse(candidate_chunks, keywords, doc_ids, k)
        scored = [
            (chunk, self.score_chunk(chunk, keywords)) for chunk in candidate_chunks
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]

    def score_chunk(self, chunk: Chunk, keywords: List[str]) -> float:
        """
        Score chunk by keyword overlap.

        Uses a hybrid scheme so exact-number matches are decisive:
        - Percentage / currency keywords: flat +30 presence bonus (NOT
          TF-counted). An exact number like "9.9%" is highly disambiguating,
          so any chunk containing it outranks chunks that merely repeat topic
          words many times. This is key for factual/number questions.
        - Plain numbers: flat +12 presence bonus.
        - Topic words: TF-counted at weight 1.0.

        Args:
            chunk: Chunk to score
            keywords: Keywords to match

        Returns:
            Matching score (higher = better)
        """
        if not keywords:
            return 0.0
        score = 0.0
        content_lower = chunk.content.lower()

        for keyword in keywords:
            kw = keyword.lower()
            if kw not in content_lower:
                continue
            kind = self._keyword_kind(keyword)
            if kind == "figure":
                # Flat presence bonus — one exact number = decisive
                score += 30.0
            elif kind == "number":
                score += 12.0
            else:
                # Topic words: TF-weighted
                score += content_lower.count(kw) * 1.0

        return score

    @staticmethod
    def _keyword_kind(keyword: str) -> str:
        """
        Classify a keyword for scoring.

        Args:
            keyword: A single keyword

        Returns:
            "figure" (percentage/currency), "number" (plain digits), or "word"
        """
        if not re.search(r"\d", keyword):
            return "word"
        if "%" in keyword or re.search(r"[亿万]", keyword):
            return "figure"
        return "number"

    def retrieve(
        self,
        question: str,
        doc_ids: Optional[List[str]] = None,
        top_k: Optional[int] = None,
        expand: bool = False
    ) -> List[Tuple[Chunk, float]]:
        """
        Retrieve relevant chunks for question.

        Hybrid retrieval (Qwen semantic + BM25) fused via RRF when embeddings
        are loaded. With expand=True and a query_expander set, runs multi-query
        retrieval: the original query plus reformulations each produce a
        dense+sparse pair, all fused via RRF — pure recall improvement for
        paraphrase/synonym mismatch. Falls back to keyword retrieval when no
        embeddings. Cross-document diversity preserved in all modes.

        Args:
            question: Question text
            doc_ids: Optional document IDs to filter
            top_k: Override retriever's default top_k for this call
            expand: If True and query_expander is set, run multi-query fusion

        Returns:
            List of (chunk, score) tuples
        """
        k = top_k if top_k is not None else self.top_k
        hybrid = os.getenv("HYBRID_RETRIEVAL", "true").lower() == "true"
        use_expand = expand and self.query_expander is not None

        # Multi-query: original + reformulations (each becomes a dense+sparse pair)
        queries = [question]
        if use_expand:
            try:
                queries = [question] + list(self.query_expander(question, n=2))
            except Exception as e:
                logger.debug(f"query expansion failed, single-query: {e}")
                queries = [question]

        multi_query = len(queries) > 1

        if self.embeddings is not None and (hybrid or multi_query):
            # Each query contributes a dense (semantic) list; hybrid adds a
            # BM25 sparse list per query. All fused via RRF. token-neutral
            # (retrieval not counted in answer tokens); BM25 is local compute.
            branch_k = max(k * 3, 20)
            lists: List[List[Tuple[Chunk, float]]] = []
            for q in queries:
                lists.append(self._retrieve_semantic(q, doc_ids, branch_k, diverse=False))
                if hybrid:
                    lists.append(self._retrieve_bm25(q, doc_ids, branch_k, diverse=False))
            fused = self._rrf_fuse_multi(lists)
            if doc_ids and len(set(c.doc_id for c, _ in fused)) > 1:
                top_chunks = self._diversity_on_scored(fused, k)
            else:
                top_chunks = fused[:k]
            mode = "hybrid" + (f"+{len(queries)}q" if multi_query else "")
        elif self.embeddings is not None:
            top_chunks = self._retrieve_semantic(question, doc_ids, k)
            mode = "semantic"
        else:
            top_chunks = self._retrieve_keyword(question, doc_ids, k)
            mode = "keyword"

        logger.info(
            f"Retrieved {len(top_chunks)} chunks [{mode}] "
            f"(max_score={top_chunks[0][1] if top_chunks else 0:.3f}, "
            f"docs={len(set(c.doc_id for c, _ in top_chunks))})"
        )
        return top_chunks

    def _retrieve_diverse(
        self,
        candidate_chunks: List[Chunk],
        keywords: List[str],
        doc_ids: List[str],
        k: int,
    ) -> List[Tuple[Chunk, float]]:
        """
        Retrieve with per-document quota for evidence diversity.

        Takes the top (k // n_docs + 1) chunks from EACH referenced doc,
        then re-ranks the combined pool by score and returns k overall.
        Guarantees every referenced document contributes evidence.

        Args:
            candidate_chunks: Pre-filtered chunks (within doc_ids)
            keywords: Extracted keywords
            doc_ids: Document IDs referenced by the question
            k: Number of chunks to return

        Returns:
            Diverse top-k (chunk, score) list
        """
        n_docs = len(set(c.doc_id for c in candidate_chunks))
        per_doc = max(1, k // n_docs + 1)

        merged: List[Tuple[Chunk, float]] = []
        for did in set(c.doc_id for c in candidate_chunks):
            doc_chunks = [c for c in candidate_chunks if c.doc_id == did]
            scored = [
                (chunk, self.score_chunk(chunk, keywords)) for chunk in doc_chunks
            ]
            scored.sort(key=lambda x: x[1], reverse=True)
            merged.extend(scored[:per_doc])

        # Re-rank merged pool and take top_k
        merged.sort(key=lambda x: x[1], reverse=True)
        return merged[:k]

    def get_evidence_content(self, chunks: List[Tuple[Chunk, float]]) -> List[str]:
        """
        Extract content from retrieved chunks.

        Args:
            chunks: List of (chunk, score) tuples

        Returns:
            List of chunk contents
        """
        return [chunk.content for chunk, _ in chunks]

    def doc_char_len(self, doc_id: str) -> int:
        """
        Total character length of a document (sum of its chunks).

        Used to decide whether a referenced doc fits in the long-context
        window (feed whole) vs needs chunk retrieval.

        Args:
            doc_id: Document ID

        Returns:
            Total character count, 0 if doc not found
        """
        return sum(len(c.content) for c in self.chunks if c.doc_id == doc_id)

    def get_full_doc(self, doc_id: str) -> str:
        """
        Reconstruct a document's full text from its chunks, in order.

        Chunks are sorted by their 'start' offset so the reconstructed text
        reads in document order. Minor chunk overlap (CHUNK_OVERLAP) produces
        negligible duplication. Used for the long-context full-doc path — the
        model reads the whole referenced document, eliminating chunk-level
        recall loss.

        Args:
            doc_id: Document ID

        Returns:
            Full document text, empty string if doc not found
        """
        parts = [c for c in self.chunks if c.doc_id == doc_id]
        if not parts:
            return ""
        parts.sort(key=lambda c: c.start)
        return "\n".join(c.content for c in parts)


# Singleton instance
_retriever: Optional[Retriever] = None


def get_retriever(top_k: int = 3) -> Retriever:
    """Get or create retriever singleton"""
    global _retriever
    if _retriever is None:
        _retriever = Retriever(top_k=top_k)
    return _retriever