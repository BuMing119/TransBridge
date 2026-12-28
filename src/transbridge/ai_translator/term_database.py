# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""
术语库管理模块。

提供：
- DynamicTermDatabase：按 ESP stem 绑定，持久化到 data/ai_translator/{stem}/{stem}_terms.json
- TermDatabaseManager：加载 dynamic/paratranz/json/csv/excel，按优先级合并，支持缓存
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import logging
import re
from typing import TYPE_CHECKING
import unicodedata

from transbridge.ai_translator.term_formats import TermEntry
from transbridge.ai_translator.term_validation import valid_term_pair
from transbridge.application.translation.entry_alias import ai_entry_key

from .dynamic_term_db import DynamicTermDatabase as DynamicTermDatabase
from .legacy_term_sources import load_local_terms, load_paratranz_terms
from .literal_term_recall import LiteralTermRecall
from .related_terms import RELATED_TERM_LIMIT, select_related_terms
from .shared_term_snapshot import FrozenTermEntry
from .term_lookup_cache import TermLookupCache, invalidate_lookup_load, lookup_view
from .term_semantic_retriever import TermSemanticRetriever
from .term_source_cache import CACHE_FILES as CACHE_FILES, TermSourceCache

if TYPE_CHECKING:
    from transbridge.application.terminology.effective import EffectiveSnapshotStatus, TerminologyLookupContext
    from transbridge.converter.translation_entry import TranslationEntry
    from transbridge.paratranz.config_manager import LLMConfig

    from .legacy_term_policy import LegacyTermFilterPort
    from .project_terminology_adapter import ProjectTerminologyAdapter
    from .shared_term_pool import SharedTermPool

logger = logging.getLogger(__name__)

_TERM_WHITESPACE_RE = re.compile(r"\s+")


def _normalized_term_text(value: str) -> str:
    return _TERM_WHITESPACE_RE.sub(" ", unicodedata.normalize("NFKC", value)).strip()


def _normalized_primary_term(value: str) -> str:
    return _normalized_term_text(value).casefold()


@dataclass
class ScopedTermMatches:
    """Batch-wide union plus per-entry direct matches and ranked semantic candidates."""

    flat_terms: dict[str, str]
    terms_by_entry: dict[str, dict[str, str]]
    related_terms_by_entry: dict[str, dict[str, str]] = field(default_factory=dict)


def shared_term_pool_for(manager: object) -> SharedTermPool | None:
    """Return the task-owned pool without initializing a source-local database."""
    try:
        return manager.shared_term_pool
    except AttributeError:
        # Remove when all injected managers expose the public shared_term_pool property.
        return getattr(manager, "_shared_term_pool", None)


class TermDatabaseManager:
    """
    加载多来源术语，按 priority 顺序合并（后加载的优先级高的覆盖低的），
    返回统一术语列表。

    支持向量语义检索：
    - 首次加载时自动构建 FAISS 索引
    - 术语库变化时可重建索引
    - 通过 match_terms_enhanced 启用两阶段召回
    """

    def __init__(
        self,
        config: LLMConfig,
        esp_path: str,
        paratranz_client=None,
        project_id: int | None = None,
        *,
        effective_loader: ProjectTerminologyAdapter | None = None,
        terminology_context: TerminologyLookupContext | None = None,
        legacy_term_filter: LegacyTermFilterPort | None = None,
        shared_term_pool: SharedTermPool | None = None,
        generated_term_plugin_id: str | None = None,
        reference_store=None,
        reference_source: str | None = None,
    ):
        self._config = config
        self._esp_path = esp_path
        self._paratranz_client = paratranz_client
        self._project_id = project_id
        self._effective_loader = effective_loader
        if terminology_context is None and shared_term_pool is not None:
            from transbridge.application.terminology.effective import TerminologyLookupContext

            terminology_context = TerminologyLookupContext(*shared_term_pool.identity[:2])
        self._terminology_context = terminology_context
        self._legacy_term_filter = legacy_term_filter
        self._shared_term_pool = shared_term_pool
        self._generated_term_plugin_id = generated_term_plugin_id
        self._reference_store = reference_store
        self._reference_source = reference_source or esp_path
        if shared_term_pool is not None:
            if terminology_context is not None and shared_term_pool.identity[:2] != (
                terminology_context.local_project_id,
                terminology_context.local_variant_id,
            ):
                raise ValueError("shared terminology does not belong to the manager Project/Variant")
            if shared_term_pool.identity[2] != config.target_lang:
                raise ValueError("shared terminology does not belong to the manager target language")
        if terminology_context is not None and terminology_context.plugin_id is not None:
            raise ValueError("TermDatabaseManager base terminology context must not select a plugin")
        self._retrieval_enabled = getattr(config, "retrieval_enabled", True)
        self._dynamic_db: DynamicTermDatabase | SharedTermPool | None = shared_term_pool
        self._local_dynamic_db: DynamicTermDatabase | None = None
        self._legacy_terms: list[TermEntry] | None = None
        self._merged_terms: list[TermEntry] = []  # 缓存合并后的术语列表
        self._project_terminology_status: EffectiveSnapshotStatus | None = None
        self._semantic_index = TermSemanticRetriever(self._snapshot_identity, self._effective_terms)
        self._load_log: list[tuple[str, int, str | None]] = []  # (source, count, error)
        self._load_completed = False
        self._lookup_cache = TermLookupCache()

        self._source_cache = TermSourceCache(esp_path)

    @property
    def shared_term_pool(self) -> SharedTermPool | None:
        return self._shared_term_pool

    def get_dynamic_db(self) -> DynamicTermDatabase | SharedTermPool:
        if self._dynamic_db is None:
            store = getattr(self, "_reference_store", None)
            if store is None:
                self._dynamic_db = DynamicTermDatabase(self._esp_path)
                self._dynamic_db.load()
            else:
                self._dynamic_db = store.dynamic_database(
                    self._reference_source, lambda: DynamicTermDatabase(self._esp_path)
                )
        return self._dynamic_db

    @invalidate_lookup_load
    def load_all(self, *, stop_event=None) -> dict[str, str]:
        """按 term_priority 顺序加载并合并，优先级从低到高（后者覆盖前者）。返回 {term: translation}。"""
        if not self._retrieval_enabled:
            self._legacy_terms = []
            self._merged_terms = []
            self._project_terminology_status = None
            self._load_log = []
            self._load_completed = True
            return {}
        from .task_reference_snapshot import load_manager_references

        self._legacy_terms = load_manager_references(self)
        self._merged_terms = list(self._legacy_terms)
        loader = getattr(self, "_effective_loader", None)
        context = getattr(self, "_terminology_context", None)
        vector_identity = "legacy-global"
        if loader is not None and context is not None:
            projected = loader.load(context, self._legacy_terms)
            self._merged_terms = list(projected.entries)
            self._project_terminology_status = projected.status
            vector_identity = projected.snapshot_identity
            diagnostic = "; ".join(projected.diagnostics) or None
            self._load_log.append(("project-terminology", len(projected.entries), diagnostic))
        self._load_completed = True
        if self._shared_term_pool is not None:
            vector_identity = self._snapshot_identity(context)
            self._merged_terms = self._effective_terms()

        # Disabled retrieval must not import or initialize any vector backend.
        embedding_mode = getattr(getattr(self._config, "embedding", None), "mode", "disabled")
        if getattr(self._config, "enable_semantic_match", False) and embedding_mode != "disabled":
            self._load_log.append(
                self._semantic_index.initialize(
                    self._config,
                    self._esp_path,
                    self._merged_terms,
                    vector_identity,
                    stop_event=stop_event,
                )
            )

        return {e.term: e.translation for e in self._merged_terms}

    def _save_source_cache(self, source: str, entries: list[TermEntry]) -> None:
        self._source_cache.write(source, entries)

    def _load_source_cache(self, source: str) -> list[TermEntry] | None:
        return self._source_cache.read(source)

    def save_merged_cache(self, entries: list[TermEntry]) -> None:
        """Save the merged source snapshot for offline consumers."""
        self._source_cache.write("merged", entries, sources=self._config.term_priority if self._config else [])

    @staticmethod
    def load_merged_cache(esp_path: str) -> list[TermEntry]:
        """Read a merged snapshot without constructing a manager."""
        return TermSourceCache(esp_path, create=False).read("merged") or []

    def _load_all_with_metadata(self) -> list[TermEntry]:
        """加载并合并术语，保留 case_sensitive 等元数据。"""
        from .task_reference_snapshot import load_reference_source

        loaders = {
            "dynamic": self._load_dynamic,
            "paratranz": self._load_paratranz,
            "json": self._load_json,
            "csv": self._load_csv,
            "excel": self._load_excel,
        }
        term_map: dict[str, TermEntry] = {}
        # 低优先级先加载，高优先级后加载覆盖
        for source in reversed(self._config.term_priority):
            loader = loaders.get(source)
            if loader:
                entries, diagnostic = load_reference_source(self, source, loader)
                entries = self._filter_legacy_entries(source, entries)
                for entry in entries:
                    term_map[entry.term] = entry
                self._load_log.append((source, len(entries), diagnostic))

        merged = list(term_map.values())
        # 保存合并后的缓存
        self.save_merged_cache(merged)
        return merged

    def _filter_legacy_entries(self, source: str, entries: list[TermEntry]) -> list[TermEntry]:
        policy = getattr(self, "_legacy_term_filter", None)
        if policy is None:
            return entries
        return list(policy.filter_entries(source, entries))

    def get_load_log(self) -> list[tuple[str, int, str | None]]:
        """返回各来源加载结果：[(source, count, error_or_None), ...]。"""
        return list(self._load_log)

    def has_term(self, term: str) -> bool:
        """检查 term 是否已存在于任意来源（大小写不敏感）。"""
        return self.resolve_term(term) is not None

    def resolve_term(
        self,
        term: str,
        context: TerminologyLookupContext | None = None,
    ) -> TermEntry | None:
        """返回当前来源优先级下生效的同名术语；没有匹配时返回 ``None``。

        该窄接口供冲突裁决读取权威译法，避免调用方依赖内部合并缓存。
        首版只解析主术语的规范化同名匹配，不把 variant 当作候选冲突。
        """
        if not getattr(self, "_retrieval_enabled", True):
            return None
        loader = getattr(self, "_effective_loader", None)
        base_context = getattr(self, "_terminology_context", None)
        lookup_context = context or base_context
        if loader is not None and lookup_context is not None:
            return loader.resolve(term, lookup_context, lambda value: self._resolve_legacy_term(value, lookup_context))
        return self._resolve_legacy_term(term, lookup_context)

    def _resolve_legacy_term(self, term: str, context: TerminologyLookupContext | None = None) -> TermEntry | None:
        term_key = _normalized_primary_term(term)
        if not term_key:
            return None
        resolved: TermEntry | None = None
        entries = self._legacy_effective_terms(context) if hasattr(self, "_legacy_terms") else self._effective_terms()
        for entry in entries:
            if _normalized_primary_term(entry.term) == term_key:
                # _effective_terms() follows the same low-to-high source order
                # used to build exact-match maps, so later entries are authoritative.
                resolved = entry
        return resolved.mutable_copy() if isinstance(resolved, FrozenTermEntry) else resolved

    def _legacy_effective_terms(self, context: TerminologyLookupContext | None = None) -> list[TermEntry]:
        legacy = getattr(self, "_legacy_terms", None)
        if legacy is None:
            legacy = self._merged_terms
        merged_terms_set = {entry.term.lower() for entry in legacy}
        pool = getattr(self, "_shared_term_pool", None)
        dynamic = (
            pool.snapshot(None if context is None else context.plugin_id).records
            if pool is not None
            else self.get_dynamic_db().as_list()
        )
        extra = [entry for entry in dynamic if entry.term.lower() not in merged_terms_set]
        return list(legacy) + extra

    def _effective_terms(self, context: TerminologyLookupContext | None = None) -> list[TermEntry]:
        """返回合并后的术语列表，并补充翻译过程中动态追加的新条目。"""
        if not getattr(self, "_retrieval_enabled", True):
            return []
        if not self._merged_terms and not getattr(self, "_load_completed", False):
            self.load_all()
        loader = getattr(self, "_effective_loader", None)
        base_context = getattr(self, "_terminology_context", None)
        lookup_context = context or base_context
        if loader is not None and lookup_context is not None:
            return list(loader.load(lookup_context, self._legacy_effective_terms(lookup_context)).entries)
        if getattr(self, "_shared_term_pool", None) is not None:
            return self._legacy_effective_terms(lookup_context)
        merged_terms_set = {entry.term.lower() for entry in self._merged_terms}
        extra = [entry for entry in self.get_dynamic_db().as_list() if entry.term.lower() not in merged_terms_set]
        return self._merged_terms + extra

    def _get_term_matcher_map(
        self,
        context: TerminologyLookupContext | None = None,
    ) -> Mapping[str, tuple[str, str, bool]]:
        """
        构建术语匹配映射表。

        返回: {匹配键: (主术语, 译文, case_sensitive)}
        匹配键包括：主术语本身 + 所有变体
        """
        return lookup_view(self, context).forms

    def lookup_context_for_entry(self, entry: object) -> TerminologyLookupContext | None:
        loader = getattr(self, "_effective_loader", None)
        base = getattr(self, "_terminology_context", None)
        if base is None:
            return None
        if loader is None:
            from .project_terminology_adapter import plugin_id_from_entry

            context = base.for_plugin(plugin_id_from_entry(entry))
        else:
            context = loader.context_for_entry(base, entry)
        if context.plugin_id is None and getattr(self, "_shared_term_pool", None) is not None:
            context = context.for_plugin(getattr(self, "_generated_term_plugin_id", None))
        return context

    def match_terms_for_entry(self, entry: object) -> dict[str, str]:
        original = getattr(entry, "original", "")
        if not isinstance(original, str) or not original:
            return {}
        return lookup_view(self, self.lookup_context_for_entry(entry)).match(original)

    # ─────────────────────────── 向量索引 ─────────────────────────────

    def rebuild_vector_index(self, context: TerminologyLookupContext | None = None) -> bool:
        if not getattr(self, "_retrieval_enabled", True):
            return False
        return self._semantic_index.rebuild(context)

    def _snapshot_identity(self, context: TerminologyLookupContext | None) -> str:
        loader = getattr(self, "_effective_loader", None)
        lookup_context = context or getattr(self, "_terminology_context", None)
        identity = (
            "legacy-global" if loader is None or lookup_context is None else loader.snapshot_identity(lookup_context)
        )
        pool = getattr(self, "_shared_term_pool", None)
        if pool is None:
            return identity
        plugin_id = None if lookup_context is None else lookup_context.plugin_id
        return f"{identity}:shared:{pool.identity!r}:{plugin_id!r}:{pool.revision}"

    def semantic_match(
        self,
        text_batch: list[str],
        top_k: int = 5,
        *,
        context: TerminologyLookupContext | None = None,
    ) -> dict[str, str]:
        """Return semantic candidates from the index matching this plugin or project scope."""
        if not getattr(self, "_retrieval_enabled", True):
            return {}
        return self._semantic_index.match(text_batch, top_k, context=context)

    def match_terms_enhanced(
        self,
        entries: list[TranslationEntry],
        enable_semantic: bool = True,
        max_terms: int = 100,
        in_flight_terms: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """
        增强版术语匹配：两阶段召回策略。

        阶段1：子串扫描 - 找"明确出现"的术语
        阶段2：语义召回 - 为未命中原文补充"语义相关"的术语

        Args:
            entries: 翻译条目列表（需要 original 字段）
            enable_semantic: 是否启用语义召回
            max_terms: 术语表硬上限（防止 token 爆炸）
            in_flight_terms: 并发批次间实时共享的术语缓存（来自流式翻译）

        Returns:
            {term: translation} 合并后的术语表
        """
        return self.match_terms_scoped(
            entries=entries,
            enable_semantic=enable_semantic,
            max_terms=max_terms,
            in_flight_terms=in_flight_terms,
        ).flat_terms

    def match_terms_scoped(
        self,
        entries: list[TranslationEntry],
        enable_semantic: bool = True,
        max_terms: int = 100,
        in_flight_terms: dict[str, str] | None = None,
    ) -> ScopedTermMatches:
        """执行现有增强召回，同时保留每个术语对应的翻译条目。"""
        if not entries or max_terms <= 0 or not getattr(self, "_retrieval_enabled", True):
            return ScopedTermMatches(
                flat_terms={},
                terms_by_entry={ai_entry_key(entry): {} for entry in entries},
            )
        if self.uses_project_context():
            return self._match_terms_scoped_contextual(
                entries,
                enable_semantic=enable_semantic,
                max_terms=max_terms,
                in_flight_terms=in_flight_terms,
            )

        originals = [e.original for e in entries]
        originals_lower = [o.lower() for o in originals]

        # 阶段1：精确匹配 + 子串扫描（分优先级）
        exact_matched = self.exact_match(originals)
        substring_matched = self.match_terms(originals)

        # 按优先级分类：精确全等 > 正向子串 > 反向匹配 > in-flight > 语义
        # 优先级分数：越小越优先
        priority: dict[str, int] = {}
        for term in exact_matched:
            priority[term] = 0  # 最高优先级
        for term in substring_matched:
            if term not in priority:
                tl = term.lower()
                # 判断是正向子串还是反向匹配
                is_forward = any(tl in o for o in originals_lower)
                priority[term] = 1 if is_forward else 2

        # 合并基础匹配
        matched = {**exact_matched, **substring_matched}

        # matcher 已包含主术语与 variants；这里只保留归属，不改变候选内容。
        matcher_map = self._get_term_matcher_map()
        candidate_terms_by_entry: dict[str, set[str]] = {ai_entry_key(entry): set() for entry in entries}
        recall_by_original = {original: LiteralTermRecall((original,)) for original in dict.fromkeys(originals)}
        for entry in entries:
            recall = recall_by_original[entry.original]
            scoped_terms = candidate_terms_by_entry[ai_entry_key(entry)]
            for match_key, (main_term, _translation, case_sensitive) in matcher_map.items():
                if main_term in scoped_terms or main_term not in matched:
                    continue
                if recall.matches(match_key, case_sensitive=case_sensitive):
                    scoped_terms.add(main_term)

        # 合并 in-flight 术语（并发批次实时产生的术语）
        if in_flight_terms:
            for term, trans in in_flight_terms.items():
                if not valid_term_pair(term, trans):
                    continue
                if term not in matched:
                    matched[term] = trans
                    priority[term] = 2  # 与反向匹配同级
                for entry in entries:
                    if recall_by_original[entry.original].matches(term, case_sensitive=False):
                        candidate_terms_by_entry[ai_entry_key(entry)].add(term)

        related_by_original = {}
        if enable_semantic:
            related_by_original = self._semantic_index.hybrid(originals, substring_matched)
            for candidates in related_by_original.values():
                for term, translation in candidates.items():
                    if term not in matched:
                        matched[term] = translation
                        priority[term] = 3

        # 硬上限保护：按优先级排序后截断
        if len(matched) > max_terms:
            # 按优先级升序，同优先级按术语长度升序（短词更基础）
            sorted_terms = sorted(matched.keys(), key=lambda t: (priority.get(t, 99), len(t)))
            matched = {t: matched[t] for t in sorted_terms[:max_terms]}

        terms_by_entry = {
            ai_entry_key(entry): {
                term: translation
                for term, translation in matched.items()
                if term in candidate_terms_by_entry[ai_entry_key(entry)]
            }
            for entry in entries
        }
        return ScopedTermMatches(
            flat_terms=matched,
            terms_by_entry=terms_by_entry,
            related_terms_by_entry={
                ai_entry_key(entry): {
                    term: translation
                    for term, translation in related_by_original[entry.original].items()
                    if term in matched
                }
                for entry in entries
                if entry.original in related_by_original
            },
        )

    def uses_project_context(self) -> bool:
        status = getattr(self, "_project_terminology_status", None)
        return getattr(status, "value", None) == "ready" or getattr(self, "_shared_term_pool", None) is not None

    def _match_terms_scoped_contextual(
        self,
        entries: list[TranslationEntry],
        *,
        enable_semantic: bool,
        max_terms: int,
        in_flight_terms: dict[str, str] | None,
    ) -> ScopedTermMatches:
        """Delegate each entry to its explicit plugin/global lookup context."""
        terms_by_entry: dict[str, dict[str, str]] = {}
        related_by_entry: dict[str, dict[str, str]] = {}
        flat_terms: dict[str, str] = {}
        for entry in entries:
            context = self.lookup_context_for_entry(entry)
            matched = self.match_terms([entry.original], context=context)
            if in_flight_terms:
                recall = LiteralTermRecall((entry.original,))
                for term, translation in in_flight_terms.items():
                    if valid_term_pair(term, translation) and recall.matches(term, case_sensitive=False):
                        matched.setdefault(term, translation)
            terms_by_entry[ai_entry_key(entry)] = matched
            flat_terms.update(matched)
            if enable_semantic:
                candidates = self.semantic_match([entry.original], top_k=RELATED_TERM_LIMIT, context=context)
                related = select_related_terms(matched, candidates)
                related_by_entry[ai_entry_key(entry)] = related
                flat_terms.update(related)
        if len(flat_terms) > max_terms:
            selected = tuple(sorted(flat_terms, key=lambda term: (len(term), term.casefold())))[:max_terms]
            flat_terms = {term: flat_terms[term] for term in selected}
            terms_by_entry = {
                key: {term: translation for term, translation in values.items() if term in flat_terms}
                for key, values in terms_by_entry.items()
            }
            related_by_entry = {
                key: {term: value for term, value in values.items() if term in flat_terms}
                for key, values in related_by_entry.items()
            }
        return ScopedTermMatches(flat_terms, terms_by_entry, related_by_entry)

    def match_terms(
        self,
        text_batch: list[str],
        *,
        context: TerminologyLookupContext | None = None,
    ) -> dict[str, str]:
        """在 text_batch 的原文中扫描匹配的术语，返回 {term: translation}。

        匹配策略（按顺序，命中即止）：
        1. 正向子串：术语或其变体是原文的子串（原有逻辑）
        2. 冠词规范化：忽略术语开头的 The/A/An 后重试正向子串
        3. 反向前缀：原文是术语/变体的词边界前缀
           例："Black Briar" → 术语 "Black Briar Lodge → 黑棘据点"
        4. 反向后缀：原文是术语/变体的词边界后缀
           例："Meadery" → 术语 "Black Briar Meadery → 黑棘酿酒坊"

        匹配到变体时，返回主术语的译文。
        """
        recall = LiteralTermRecall(text_batch)
        matched: dict[str, str] = {}
        for form, (term, translation, case_sensitive) in self._get_term_matcher_map(context).items():
            if term not in matched and recall.matches(form, case_sensitive=case_sensitive):
                matched[term] = translation
        return matched

    def exact_match(
        self,
        originals: list[str],
        *,
        context: TerminologyLookupContext | None = None,
    ) -> dict[str, str]:
        """精确匹配并按主术语汇总，供术语召回使用。"""
        return lookup_view(self, context).exact.match(originals)

    def exact_translations(
        self,
        originals: list[str],
        *,
        context: TerminologyLookupContext | None = None,
    ) -> dict[str, str]:
        """按输入原文返回精确译法，保留命中同一主术语的不同拼写。"""
        exact = lookup_view(self, context).exact
        return {text: translation for text in originals if (translation := exact.translation_for(text)) is not None}

    def _load_dynamic(self) -> list[TermEntry]:
        if getattr(self, "_shared_term_pool", None) is not None:
            # Historical per-plugin terms stay local. They are never imported
            # into the shared project's generated namespace.
            if self._local_dynamic_db is None:
                self._local_dynamic_db = DynamicTermDatabase(self._esp_path)
                self._local_dynamic_db.load()
            return self._local_dynamic_db.as_list()
        return self.get_dynamic_db().as_list()

    def _load_paratranz(self) -> list[TermEntry]:
        return load_paratranz_terms(self._paratranz_client, self._project_id)

    def _load_json(self) -> list[TermEntry]:
        return load_local_terms(self._config, "json")

    def _load_csv(self) -> list[TermEntry]:
        return load_local_terms(self._config, "csv")

    def _load_excel(self) -> list[TermEntry]:
        return load_local_terms(self._config, "excel")
