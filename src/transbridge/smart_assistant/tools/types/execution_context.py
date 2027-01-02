# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import threading
from typing import Any

# C10: 需要通过 AppContext property setter 转发的属性
# 直接赋值 ctx.xxx = yyy 会绕过 property setter 并丢失信号发射，
# 通过 __setattr__ 代理将这些写入重定向到 AppContext.safe_mutate，
# 确保变更在主线程安全执行。
_FORWARDED_ATTRS = frozenset({
    "translation_scope",
    "entry_labels",
    "label_library",
    "filter_state",
})


def _owns_current_qt_thread(app_ctx: Any) -> bool:
    thread = getattr(app_ctx, "thread", None)
    if not callable(thread):
        return False
    try:
        from PyQt6.QtCore import QThread

        return QThread.currentThread() == thread()
    except (ImportError, RuntimeError):
        return False


@dataclass
class ExecutionContext:
    """工具执行上下文，包装 AppContext + TaskManager。

    __getattr__ 代理：未命中属性自动转发到内部 AppContext，
    使 v1 工具（接收裸 AppContext）零改动兼容新 ExecutionContext。(H9)

    C10: __setattr__ 拦截对 translation_scope / entry_labels / label_library
    的赋值，通过 safe_mutate 调度到主线程执行，消除跨线程竞态。

    C10: safe_mutate(fn) 将回调调度到主线程执行。内部设置 _in_dispatch
    标志，使得 safe_mutate 回调内的 ctx.xxx = yyy 写入直接作用到 AppContext
    而非再次排队，避免延迟赋值导致的顺序错误。
    """

    app_context: Any = None
    task_manager: Any = None
    request_context: Any = None
    owner_id: str = ""
    plan_hash: str = ""
    confirmation_authority: Any = None
    confirmation_token: Any = None
    assistant_gate: Any = None
    assistant_effect_id: str = ""
    assistant_required: bool = False
    assistant_step_managed: bool = False
    card_approval: Any = None
    _target_collection: Any = field(default=None, init=False, repr=False)
    _target_version_identity: tuple[str, str] | None = field(default=None, init=False, repr=False)
    _target_project_revision: int | None = field(default=None, init=False, repr=False)
    _target_variant_revision: int | None = field(default=None, init=False, repr=False)
    _target_dictionary_source_path: str = field(default="", init=False, repr=False)
    _target_source_key: str | None = field(default=None, init=False, repr=False)
    _target_workbench_source: dict | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        app_ctx = self.app_context
        if app_ctx is None:
            return
        collection = getattr(app_ctx, "collection", None)
        object.__setattr__(self, "_target_collection", collection)
        object.__setattr__(self, "_target_version_identity", getattr(app_ctx, "active_version_identity", None))
        object.__setattr__(self, "_target_project_revision", getattr(app_ctx, "project_revision", None))
        object.__setattr__(self, "_target_variant_revision", getattr(app_ctx, "variant_revision", None))
        from transbridge.application.projects.dictionary_apply import dictionary_source_path

        from ..workbench_rows import workbench_source_identity

        object.__setattr__(self, "_target_dictionary_source_path", dictionary_source_path(app_ctx))
        object.__setattr__(self, "_target_source_key", getattr(app_ctx, "active_key", None))
        object.__setattr__(self, "_target_workbench_source", workbench_source_identity(app_ctx))

    @property
    def captured_version_identity(self) -> tuple[str, str] | None:
        """Return the admitted project and translation version, even if the desktop has switched."""
        return self._target_version_identity

    @property
    def captured_collection(self) -> Any:
        """Return the admitted collection, including any restricted row scope."""
        return self._target_collection

    @property
    def captured_workbench_source(self) -> dict | None:
        """Return the source registration captured for this operation."""
        return None if self._target_workbench_source is None else self._target_workbench_source.copy()

    # ── C10: 线程安全状态变更 ──────────────────────────────────

    def safe_mutate(self, fn: Callable[[], None]) -> None:
        """将状态变更回调调度到主线程执行。(C10)

        优先通过 AppContext.safe_mutate（信号队列 + QueuedConnection）调度，
        确保 worker 线程对共享状态的写入不会与 UI 读取产生竞态。
        在非 GUI 上下文中（app_context 未提供 safe_mutate），直接调用 fn。

        同时设置 _in_dispatch 标志，确保函数内部通过 ctx.xxx = yyy
        （__setattr__）写入 _FORWARDED_ATTRS 时，直接作用到 AppContext
        而非再次排队，避免延迟赋值导致的属性未就绪错误。
        """
        if self.assistant_gate is not None and self.assistant_effect_id:
            self.safe_mutate_wait(fn)
            return
        app_ctx = self.__dict__.get("app_context")

        def _run() -> None:
            object.__setattr__(self, "_in_dispatch", True)
            try:
                fn()
            finally:
                object.__setattr__(self, "_in_dispatch", False)

        if app_ctx is not None and hasattr(app_ctx, "safe_mutate"):
            app_ctx.safe_mutate(_run)
        else:
            _run()

    def safe_mutate_wait(self, fn: Callable[[], Any], *, timeout: float = 30.0) -> Any:
        """Run one UI mutation and wait until the queued callback has really finished.

        Tool results must not report success while a queued mutation can still fail in
        ``AppContext._on_mutation``.  Calls already on the QObject's owning thread run
        directly to avoid a self-deadlock; headless contexts keep their synchronous
        compatibility behaviour.
        """

        return self.call_on_app_thread(self.app_context, lambda: self._run_dispatched(fn), timeout=timeout)

    @staticmethod
    def call_on_app_thread(app_ctx: Any, fn: Callable[[], Any], *, timeout: float = 30.0) -> Any:
        """Dispatch a callback to the workbench thread with the caller's admission policy."""
        if app_ctx is None or not hasattr(app_ctx, "safe_mutate") or _owns_current_qt_thread(app_ctx):
            return fn()

        completed = threading.Event()
        state_lock = threading.Lock()
        state = {"phase": "queued", "result": None, "error": None}

        def queued() -> None:
            with state_lock:
                if state["phase"] != "queued":
                    completed.set()
                    return
                state["phase"] = "running"
            try:
                state["result"] = fn()
            except BaseException as exc:  # propagate the original queued failure to the tool caller
                state["error"] = exc
            finally:
                with state_lock:
                    state["phase"] = "done"
                completed.set()

        app_ctx.safe_mutate(queued)
        if not completed.wait(timeout):
            with state_lock:
                phase = state["phase"]
                if phase == "queued":
                    state["phase"] = "cancelled"
            if phase == "queued":
                raise TimeoutError("等待工作台主线程超时，排队操作已取消。")
            # Once execution has started it is unsafe to return an unconfirmed result.
            completed.wait()
        error = state["error"]
        if error is not None:
            raise error
        return state["result"]

    def run_admitted(self, fn: Callable[[], Any]) -> Any:
        """Run a worker-safe command under the existing admission guard on the calling thread."""
        return self._run_dispatched(fn)

    def _run_dispatched(self, fn: Callable[[], Any]) -> Any:
        object.__setattr__(self, "_in_dispatch", True)
        try:
            if self.assistant_gate is not None and self.assistant_effect_id:
                result = []
                decision = self.assistant_gate.commit(self.assistant_effect_id, lambda: result.append(fn()))
                if not decision.accepted:
                    raise RuntimeError(f"请求已停止或修订，修改未提交：{decision.reason}")
                return result[0]
            return fn()
        finally:
            object.__setattr__(self, "_in_dispatch", False)

    def commit_label_state(
        self,
        entry_labels: dict[str, set[str]],
        label_library: dict[str, dict],
        *,
        before: tuple[dict[str, set[str]], dict[str, dict]],
        source_identity=None,
        warnings=None,
        expected_variant_revision=None,
        exact_changes=None,
        expected_collection=None,
    ) -> object:
        """Validate the labels read before preparation, then use the latest command CAS."""

        app_ctx = self.__dict__.get("app_context")
        if app_ctx is None:
            raise RuntimeError("运行上下文未初始化，标签修改未提交。")

        def commit() -> object:
            token = self.__dict__.get("cancellation_token")
            if token is not None:
                token.raise_if_cancelled()
            identity = self.__dict__.get("_target_version_identity")
            if identity is None or getattr(app_ctx, "active_version_identity", None) != identity:
                raise RuntimeError("活动 Project/Variant 已变化，标签修改未提交。")
            if source_identity is not None:
                from ..workbench_rows import label_source_identity, workbench_source_identity

                current = getattr(app_ctx, "collection", None)
                key = getattr(app_ctx, "active_key", None)
                if self._target_workbench_source != workbench_source_identity(app_ctx):
                    raise RuntimeError("活动来源已变化，标签修改未提交。")
                if key != source_identity[0] or (
                    current is not expected_collection and label_source_identity(key, current) != source_identity
                ):
                    raise RuntimeError("活动来源已变化，标签修改未提交。")
            if (getattr(app_ctx, "label_library", None) or {}) != before[1] or (
                exact_changes is None and (getattr(app_ctx, "entry_labels", None) or {}) != before[0]
            ):
                raise RuntimeError("标签状态或标签库已变化，请重新载入后核对。")
            expected_project = app_ctx.project_revision
            expected_variant = app_ctx.variant_revision
            if expected_variant_revision is not None and expected_variant_revision != expected_variant:
                raise RuntimeError("词条或标签已变化，请重新核对操作范围。")
            from transbridge.persistence.v2.ids import ProjectId, VariantId, VariantRef

            from ..undo_capture import capture_variant_command

            project_id, variant_id = identity
            result = capture_variant_command(
                self,
                lambda: app_ctx.replace_projected_labels(
                    entry_labels,
                    label_library,
                    expected_project_revision=expected_project,
                    expected_variant_revision=expected_variant,
                    expected_variant_ref=VariantRef(VariantId(variant_id), ProjectId(project_id)),
                    **({"exact_changes": exact_changes} if exact_changes is not None else {}),
                ),
                warnings=warnings,
            )
            if hasattr(result, "is_success") and not result.is_success:
                diagnostics = tuple(getattr(result, "diagnostics", ()))
                detail = diagnostics[0].message if diagnostics else "标签变更提交失败。"
                raise RuntimeError(detail)
            value = getattr(result, "value", None)
            if isinstance(value, dict):
                project_revision = value.get("project_revision")
                variant_revision = value.get("revision")
                if project_revision is not None:
                    object.__setattr__(self, "_target_project_revision", int(project_revision))
                if variant_revision is not None:
                    object.__setattr__(self, "_target_variant_revision", int(variant_revision))
                if self.__dict__.get("_source_input_full_collection") is None:
                    object.__setattr__(self, "_target_collection", app_ctx.collection)
                    if "collection" in self.__dict__:
                        object.__setattr__(self, "collection", app_ctx.collection)
            return result

        return self.safe_mutate_wait(commit)

    # ── 属性代理 ────────────────────────────────────────────────

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        # 使用 object.__getattribute__ 访问 __dict__，避免与 metaclass 冲突
        app_ctx = object.__getattribute__(self, "__dict__").get("app_context")
        if app_ctx is not None and hasattr(app_ctx, name):
            return getattr(app_ctx, name)
        raise AttributeError(f"'{type(self).__name__}' 和 'AppContext' 均无属性 '{name}'")

    def __setattr__(self, name: str, value: Any) -> None:
        """C10: 转发对共享 AppContext 属性的写入到 safe_mutate。

        对 _FORWARDED_ATTRS 中的属性，写入通过 safe_mutate 调度到主线程执行，
        避免 worker 线程直接修改 QObject 状态。
        若已在 safe_mutate 派发中（_in_dispatch=True），则直接写入 AppContext，
        避免嵌套排队导致赋值顺序错误。
        对 app_context / task_manager 等自身字段，正常写入实例 __dict__。
        """
        if name in (
            "app_context",
            "task_manager",
            "request_context",
            "owner_id",
            "plan_hash",
            "confirmation_authority",
            "confirmation_token",
        ):
            object.__setattr__(self, name, value)
            return
        app_ctx = self.__dict__.get("app_context")
        if app_ctx is not None and name in _FORWARDED_ATTRS:
            # C10: 已在 safe_mutate 派发中（主线程）→ 直接写入 AppContext
            if self.__dict__.get("_in_dispatch"):
                setattr(app_ctx, name, value)
                return
            # 通过 safe_mutate 调度到主线程执行 property setter
            if hasattr(app_ctx, "safe_mutate"):
                app_ctx.safe_mutate(lambda n=name, v=value, a=app_ctx: setattr(a, n, v))
                return
        object.__setattr__(self, name, value)
