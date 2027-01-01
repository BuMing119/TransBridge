# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
术语向量索引模块。

提供基于 FAISS 的语义检索能力，支持：
- 离线索引构建与持久化
- 在线语义召回
- 增量更新

Embedding 编码通过 EmbeddingClient 实现，支持本地模型和 API 服务。
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
import hashlib
import json
import logging
import os
import threading
from typing import TYPE_CHECKING

import numpy as np

from ..infra.embedding_client import EmbeddingClient
from ..infra.embedding_client.client import EmbeddingCancelledError
from .term_embedding import TermEmbedding
from .term_vector_build import TermForms, VectorRows, check_cancelled, prepare_index, unique_forms
from .term_vector_manifest import VectorScope, embedding_fingerprint, vector_scope
from .term_vector_storage import load_candidate, save_index

if TYPE_CHECKING:
    from .term_database import TermEntry

logger = logging.getLogger(__name__)


def _get_faiss():
    """延迟导入 FAISS。"""
    try:
        import faiss
    except ImportError:
        logger.warning("faiss not installed, semantic matching disabled")
        return None
    return faiss


# 默认语义召回相似度阈值 (内积，归一化后 0~1)
# 低于此阈值的候选将被过滤
DEFAULT_SIMILARITY_THRESHOLD = 0.7

# 每条原文最多召回的术语数
DEFAULT_TOP_K_PER_ENTRY = 5

# 每批次术语表硬上限（防止 token 爆炸）
DEFAULT_MAX_TERMS_PER_BATCH = 50


@dataclass
class VectorSearchResult:
    """语义检索结果。"""

    term: str  # 匹配到的主术语
    translation: str  # 主术语的译文
    similarity: float  # 相似度分数 (0~1)
    matched_variant: str | None = None  # 实际匹配的变体（如果有）


def _ranked_terms(scored: Iterable[tuple[float, dict]], top_k: int) -> list[VectorSearchResult]:
    """Keep the highest-ranked match for each main term, including its matching variant."""
    results = []
    seen = set()
    for score, meta in scored:
        term = meta["term"]
        if term in seen:
            continue
        seen.add(term)
        results.append(
            VectorSearchResult(
                term=term,
                translation=meta["translation"],
                similarity=float(score),
                matched_variant=meta["text"] if meta["text"] != term else None,
            )
        )
        if len(results) >= top_k:
            break
    return results


class TermVectorIndex:
    """
    术语向量索引。

    使用 EmbeddingClient 编码术语，FAISS 构建索引，
    支持语义相似度检索。

    持久化文件：
    - data/ai_translator/{esp_stem}/{esp_stem}_terms.faiss：FAISS 索引
    - data/ai_translator/{esp_stem}/{esp_stem}_terms_meta.json：术语元数据 (term, translation, hash)
    """

    def __init__(
        self,
        esp_path: str,
        embedding_client: EmbeddingClient,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        top_k_per_entry: int = DEFAULT_TOP_K_PER_ENTRY,
        bm25_weight: float = 0.5,
        *,
        embedding: TermEmbedding | None = None,
    ):
        self._esp_path = esp_path
        self._embedding_client = embedding_client
        self._embedding = embedding or TermEmbedding(embedding_client)
        self._fingerprint = None
        self._similarity_threshold = similarity_threshold
        self._top_k_per_entry = top_k_per_entry
        self._bm25_weight = bm25_weight

        # FAISS 索引和元数据
        self._index = None
        self._term_meta: list[dict] = []  # [{text, term, translation}, ...]
        self._term_hash: str = ""  # 术语库内容 hash，用于判断是否需要重建

        # 增量索引：text → 当前有效向量行索引 + 软删除标记
        self._row_map: dict[str, int] = {}
        self._inactive_rows: set[int] = set()

        # 查询编码 LRU 缓存
        self._encode_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._cache_size: int = 512
        self._rebuild_threshold: float = 0.2

        # BM25 混合检索
        self._bm25 = None

        # 文件路径
        from transbridge.paratranz.config_manager import LLMConfig

        stem = os.path.splitext(os.path.basename(esp_path))[0]
        ai_dir = LLMConfig.get_ai_translator_dir(stem)
        self._index_path = os.path.join(ai_dir, f"{stem}_terms.faiss")
        self._meta_path = os.path.join(ai_dir, f"{stem}_terms_meta.json")

        # 可用性标记
        self._available = False
        self._init_error: str | None = None

    @property
    def available(self) -> bool:
        """向量索引是否可用。"""
        return self._available

    @property
    def init_error(self) -> str | None:
        """初始化失败时的错误信息。"""
        return self._init_error

    def close(self) -> None:
        self._available = False
        self._embedding.close()

    def _compute_term_hash(self, terms: list[TermEntry], snapshot_identity: str | None = None) -> str:
        """计算术语列表的内容 hash，包含变体。"""
        payload: object = [
            {"t": entry.term, "tr": entry.translation, "v": sorted(entry.variants)}
            for entry in sorted(terms, key=lambda item: item.term)
        ]
        if snapshot_identity is not None:
            if not snapshot_identity.strip():
                raise ValueError("vector snapshot identity must be absent or non-empty")
            payload = {"snapshot_identity": snapshot_identity, "terms": payload}
        content = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.md5(content.encode()).hexdigest()

    def build_index(
        self,
        terms: list[TermEntry],
        force: bool = False,
        *,
        snapshot_identity: str | None = None,
        stop_event: threading.Event | None = None,
    ) -> bool:
        """
        构建或更新向量索引。

        Args:
            terms: 术语列表
            force: 是否强制重建
            stop_event: 可选取消事件，触发时中断当前编码请求

        Returns:
            是否成功构建
        """
        self._available = False
        self._init_error = None
        if not terms:
            return False
        if stop_event is not None and stop_event.is_set():
            self._init_error = "Embedding encoding cancelled"
            return False
        if not self._embedding_client.available:
            self._init_error = f"Embedding client not available: {self._embedding_client.error_message}"
            logger.warning(self._init_error)
            return False
        faiss = _get_faiss()
        if faiss is None:
            self._init_error = "faiss not installed"
            return False

        new_hash = self._compute_term_hash(terms, snapshot_identity)
        scope = vector_scope(self._esp_path, snapshot_identity)
        forms = unique_forms(terms)
        try:
            check_cancelled(stop_event)
            previous = None if force else self._reuse_base(new_hash, forms, scope)
            exact = previous and previous.term_hash == new_hash and previous.matching(forms).keys() == forms.keys()
            if exact:
                candidate = previous
            else:
                candidate = prepare_index(
                    forms,
                    new_hash,
                    previous=previous,
                    faiss=faiss,
                    embedding=self._embedding,
                    stop_event=stop_event,
                    rebuild_threshold=self._rebuild_threshold,
                )
            check_cancelled(stop_event)
            bm25 = self._build_bm25(candidate.terms)
            fingerprint = embedding_fingerprint(self._embedding_client, scope=scope)
            check_cancelled(stop_event)
            if not exact:
                self._save_index(candidate, scope, stop_event)

            # The retriever holds its publication lock across build_index.
            if fingerprint != self._fingerprint:
                self._encode_cache.clear()
            self._fingerprint = fingerprint
            self._index = candidate.index
            self._term_meta = candidate.terms
            self._row_map = candidate.active
            self._inactive_rows = candidate.inactive
            self._term_hash = new_hash
            self._bm25 = bm25
            self._available = True
            logger.info("%s vector index with %d active terms", "Loaded" if exact else "Built", len(forms))
            return True
        except EmbeddingCancelledError:
            self._init_error = "Embedding encoding cancelled"
            logger.info("Vector index build cancelled")
        except Exception as exc:
            # Provider failures may contain the request or the user's terminology.
            self._init_error = f"Failed to build index: {type(exc).__name__}"
            status = getattr(exc, "status_code", None)
            if isinstance(status, int):
                self._init_error += f" (HTTP {status})"
            logger.error(self._init_error)
        return False

    @staticmethod
    def _build_bm25(rows):
        """用候选术语构建 BM25，取消后不修改已发布的检索状态。"""
        try:
            from rank_bm25 import BM25Okapi
        except ImportError:
            logger.warning("rank_bm25 not installed, hybrid retrieval disabled")
            return None
        tokenized = [row["text"].split() for row in rows]
        return BM25Okapi(tokenized) if tokenized else None

    def search_hybrid(
        self,
        query: str,
        top_k: int | None = None,
    ) -> list[VectorSearchResult]:
        """BM25 + 向量加权融合检索（单条）；_bm25 缺失时退化为纯向量。"""
        if self._bm25 is None:
            return self.search(query, top_k)
        batch = self.search_hybrid_batch([query], top_k)
        return batch.get(query, [])

    def search_hybrid_batch(
        self,
        queries: list[str],
        top_k: int | None = None,
    ) -> dict[str, list[VectorSearchResult]]:
        """BM25 + 向量加权融合批量检索；_bm25 缺失时退化为纯向量。"""
        if top_k is None:
            top_k = self._top_k_per_entry
        if self._bm25 is None:
            return self.search_batch(queries, top_k)
        if not self._available or self._index is None:
            return {q: [] for q in queries}
        if not self._embedding_client.available:
            return {q: [] for q in queries}
        if not queries:
            return {}

        vec_results = {}
        try:
            vec_results = self._search_batch(queries, top_k * 2)
            results: dict[str, list[VectorSearchResult]] = {}
            a = self._bm25_weight if 0.0 <= self._bm25_weight <= 1.0 else 0.5
            for q in dict.fromkeys(queries):
                tokenized = [t for t in q.split() if t]
                if not tokenized:
                    results[q] = []
                    continue
                bm25_raw = self._bm25.get_scores(tokenized)

                # BM25 归一化到 [0,1]
                if bm25_raw.size > 0 and bm25_raw.max() > bm25_raw.min():
                    bm25_norm = (bm25_raw - bm25_raw.min()) / (bm25_raw.max() - bm25_raw.min())
                else:
                    bm25_norm = np.zeros_like(bm25_raw)

                # BM25 top-k 行索引
                if bm25_raw.size > 0:
                    bm25_top_idx = set(int(i) for i in np.argsort(-bm25_raw)[: top_k * 2])
                else:
                    bm25_top_idx = set()

                # 候选行 = 向量 top-k ∪ BM25 top-k（排除失效行）
                cand_rows: set[int] = set()
                for r in vec_results.get(q, []):
                    row = self._row_map.get(r.matched_variant or r.term)
                    if row is not None:
                        cand_rows.add(row)
                cand_rows.update(i for i in bm25_top_idx if i not in self._inactive_rows)

                # 融合打分
                scored: list[tuple[float, dict]] = []
                for row in cand_rows:
                    if row in self._inactive_rows or row >= len(self._term_meta):
                        continue
                    vec_sim = 0.0
                    for r in vec_results.get(q, []):
                        if self._row_map.get(r.matched_variant or r.term) == row:
                            vec_sim = r.similarity
                            break
                    b = float(bm25_norm[row]) if row < len(bm25_norm) else 0.0
                    fused = a * vec_sim + (1.0 - a) * b
                    scored.append((fused, self._term_meta[row]))
                scored.sort(key=lambda x: -x[0])

                results[q] = _ranked_terms(scored, top_k)
            return results
        except EmbeddingCancelledError:
            return {q: [] for q in queries}
        except Exception as exc:
            logger.warning("Hybrid search failed (%s)", type(exc).__name__)
            return {q: vec_results.get(q, [])[:top_k] for q in queries}

    def _reuse_base(self, expected_hash: str, forms: TermForms, scope: VectorScope) -> VectorRows | None:
        if self._index is not None and self._fingerprint == embedding_fingerprint(self._embedding_client, scope=scope):
            return VectorRows(self._index, self._term_meta, self._row_map, self._term_hash)
        return self._try_load_index(expected_hash, forms, scope)

    def _try_load_index(self, expected_hash: str, forms: TermForms, scope: VectorScope) -> VectorRows | None:
        if not os.path.exists(self._index_path) or not os.path.exists(self._meta_path):
            return None
        try:
            return load_candidate(
                self._index_path,
                self._meta_path,
                faiss=_get_faiss(),
                client=self._embedding_client,
                term_hash=expected_hash,
                forms=forms,
                scope=scope,
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            logger.warning("Failed to load existing vector index (%s), rebuilding", type(exc).__name__)
            return None

    def _save_index(self, candidate: VectorRows, scope: VectorScope, stop_event: threading.Event | None) -> None:
        save_index(
            self._index_path,
            self._meta_path,
            faiss=_get_faiss(),
            client=self._embedding_client,
            term_hash=candidate.term_hash,
            rows=candidate.terms,
            index=candidate.index,
            scope=scope,
            stop_event=stop_event,
        )

    def _vector_candidates(self, scores, rows):
        for score, row in zip(scores, rows):
            if row < 0 or row >= len(self._term_meta) or row in self._inactive_rows:
                continue
            if score < self._similarity_threshold:
                continue
            yield score, self._term_meta[row]

    def search(
        self,
        query: str,
        top_k: int | None = None,
    ) -> list[VectorSearchResult]:
        """
        语义检索。

        Args:
            query: 查询文本（通常是原文或原文片段）
            top_k: 返回候选数量，默认使用实例配置

        Returns:
            按相似度降序排列的候选列表（按主术语去重）
        """
        return self.search_batch([query], top_k)[query]

    def search_batch(
        self,
        queries: list[str],
        top_k: int | None = None,
    ) -> dict[str, list[VectorSearchResult]]:
        """
        批量语义检索。

        Args:
            queries: 查询文本列表
            top_k: 每个查询返回的候选数量，默认使用实例配置

        Returns:
            {query: [VectorSearchResult, ...]}
        """
        try:
            return self._search_batch(queries, top_k)
        except EmbeddingCancelledError:
            return {q: [] for q in queries}

    def _search_batch(self, queries: list[str], top_k: int | None) -> dict[str, list[VectorSearchResult]]:
        if top_k is None:
            top_k = self._top_k_per_entry

        results: dict[str, list[VectorSearchResult]] = {q: [] for q in queries}
        queries = [q for q in results if q.strip()]
        if not queries or not self._available or self._index is None or not self._embedding_client.available:
            return results

        try:
            # 分离缓存命中/未命中，未命中的批量编码
            cached: dict[str, np.ndarray] = {}
            to_encode: list[str] = []
            for q in queries:
                if self._cache_size > 0 and q in self._encode_cache:
                    self._encode_cache.move_to_end(q)
                    cached[q] = self._encode_cache[q]
                else:
                    to_encode.append(q)

            if to_encode:
                embeddings = self._embedding.encode_query(to_encode)
                for q, vec in zip(to_encode, embeddings):
                    if self._cache_size > 0:
                        self._encode_cache[q] = vec
                        if len(self._encode_cache) > self._cache_size:
                            self._encode_cache.popitem(last=False)
                    cached[q] = vec

            query_embeddings = np.asarray([cached[q] for q in queries], dtype=np.float32)

            # 批量检索（多取以容纳失效行）
            k = min(top_k * 2, self._index.ntotal)
            if k <= 0:
                return results
            similarities, indices = self._index.search(query_embeddings, k)
            for query, scores, rows in zip(queries, similarities, indices, strict=True):
                results[query] = _ranked_terms(self._vector_candidates(scores, rows), top_k)
            return results

        except EmbeddingCancelledError:
            raise
        except Exception as exc:
            logger.warning("Batch vector search failed (%s)", type(exc).__name__)
            return {q: [] for q in results}

    def delete_index_files(self) -> None:
        """删除索引文件（术语库清空或重置时调用）。"""
        for path in [self._index_path, self._meta_path]:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception as e:
                    logger.warning(f"Failed to delete {path}: {e}")
