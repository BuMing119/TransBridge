# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Authenticate and select one isolated thread before passing any turn to Codex."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
import logging
from tempfile import TemporaryDirectory
from threading import Event

from transbridge import __version__
from transbridge.application.translation.ai_request_budget import EventState
from transbridge.infra.llm_reasoning import ReasoningIntent

from .discovery import cli_candidates
from .errors import CodexError
from .isolation import IncompatibleServer, child_environment, server_command, thread_params, verified_thread
from .model import CodexModel
from .pool import CodexProcessPool, ServerProcess
from .rpc import CodexRpc, CodexRpcError, UnsupportedRpc

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CodexSession:
    rpc: CodexRpc
    thread_id: str
    model: str
    effort: str | None


def _read_models(rpc: CodexRpc) -> tuple[CodexModel, ...]:
    models = {}
    params = {"modelProvider": "openai", "includeHidden": False}
    seen = set()
    while True:
        page = rpc.call("model/list", params)
        if not isinstance(page.get("data"), list):
            raise IncompatibleServer("Codex 模型目录格式不兼容，请更新 Codex。")
        for item in page["data"]:
            if not isinstance(item, dict) or item.get("hidden"):
                continue
            modalities = item.get("inputModalities", ["text"])
            options = item.get("supportedReasoningEfforts")
            if not isinstance(modalities, list) or "text" not in modalities or not isinstance(options, list):
                continue
            name, default = item.get("model"), item.get("defaultReasoningEffort")
            efforts = tuple(
                option["reasoningEffort"]
                for option in options
                if isinstance(option, dict) and isinstance(option.get("reasoningEffort"), str)
            )
            if isinstance(name, str) and name.strip() and default and default in efforts:
                models[name] = CodexModel(name, item.get("isDefault") is True, efforts, default)
        cursor = page.get("nextCursor")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in seen:
            raise CodexError("Codex 模型列表分页无效。")
        seen.add(cursor)
        params = {**params, "cursor": cursor}
    if not models:
        raise CodexError("当前 ChatGPT 账号没有可用的 Codex 文本模型，请检查登录和模型权限。")
    return tuple(models.values())


def _prepare(rpc: CodexRpc, cwd: str, instructions: str, intent: ReasoningIntent) -> CodexSession:
    account = rpc.call("account/read", {"refreshToken": False}).get("account")
    if not isinstance(account, dict) or account.get("type") != "chatgpt":
        raise CodexError("请先在 Codex 使用 ChatGPT 登录。此服务不使用 API Key。")
    # Describe the work, leaving both model and effort to the user's Codex runtime.
    hint = {
        ReasoningIntent.PREFER_DIRECT: "Prefer a fast, direct answer with minimal or no reasoning when suitable.",
        ReasoningIntent.PREFER_LOW: "Prefer low reasoning effort when suitable.",
    }.get(intent)
    if hint:
        instructions = f"{instructions}\n\n{hint}".strip()
    result = rpc.call("thread/start", thread_params(cwd, instructions))
    thread_id = verified_thread(result)
    effort = result.get("reasoningEffort")
    return CodexSession(rpc, thread_id, result["model"], effort if isinstance(effort, str) else None)


def _connect(process: ServerProcess, executable: str, *, timeout: float, cancelled: EventState) -> CodexRpc:
    cwd = process.resources.enter_context(TemporaryDirectory(prefix="tb-codex-"))
    rpc = process.resources.enter_context(
        CodexRpc(
            command=server_command(executable), cwd=cwd, env=child_environment(), timeout=timeout, cancelled=cancelled
        )
    )
    rpc.call(
        "initialize",
        {
            "clientInfo": {"name": "transbridge", "title": "TransBridge", "version": __version__},
            "capabilities": {"experimentalApi": True, "explicitGatewayOauth": True},
        },
    )
    rpc.notify("initialized")
    process.rpc = rpc
    return rpc


def _start(
    process: ServerProcess,
    cwd: str,
    instructions: str,
    intent: ReasoningIntent,
    *,
    timeout: float,
    cancelled: EventState,
) -> CodexSession:
    if process.rpc is not None:
        return _prepare(process.rpc, cwd, instructions, intent)

    candidates = cli_candidates()
    for index, executable in enumerate(candidates):
        try:
            rpc = _connect(process, executable, timeout=timeout, cancelled=cancelled)
            return _prepare(rpc, cwd, instructions, intent)
        except (IncompatibleServer, CodexRpcError, TimeoutError) as exc:
            # Fallback is confined to startup. Never replay a turn or retry a service error.
            incompatible = isinstance(exc, (IncompatibleServer, UnsupportedRpc))
            if (process.rpc is not None and not incompatible) or index + 1 == len(candidates):
                raise
            process.close()
            _LOG.info("Codex startup or protocol incompatible, trying the next installed CLI (%s)", type(exc).__name__)
    raise CodexError("未找到 Codex，请安装桌面版或将兼容的 Codex CLI 加入 PATH。")


def _unsubscribe(process: ServerProcess, session: CodexSession, cancelled: EventState) -> None:
    try:
        session.rpc.begin_request(timeout=2, cancelled=cancelled)
        result = session.rpc.call("thread/unsubscribe", {"threadId": session.thread_id})
        if result.get("status") not in ("unsubscribed", "notLoaded", "notSubscribed"):
            raise CodexRpcError("Unexpected thread/unsubscribe status")
    except (CodexError, TimeoutError) as exc:
        # The answer is complete. A cleanup failure must not trigger a second inference.
        _LOG.warning("Discarding Codex process after failed unsubscribe (%s)", type(exc).__name__)
        process.close()


@contextmanager
def open_session(
    *,
    cancelled: EventState,
    timeout: float,
    instructions: str = "",
    intent: ReasoningIntent = ReasoningIntent.INHERIT,
    pool: CodexProcessPool | None = None,
) -> Iterator[CodexSession]:
    """Borrow one connection but always start a new isolated thread and working directory."""
    lease = closing(ServerProcess()) if pool is None else pool.borrow(timeout=timeout, cancelled=cancelled)
    with lease as process, TemporaryDirectory(prefix="tb-codex-input-") as cwd:
        session = _start(process, cwd, instructions, intent, timeout=timeout, cancelled=cancelled)
        if session.thread_id in process.thread_ids:
            raise CodexError("Codex 返回了已使用的线程，已停止本次请求。")
        process.thread_ids.add(session.thread_id)
        yield session
        if pool is not None:
            _unsubscribe(process, session, cancelled)


def list_models(*, cancelled: Event | None = None) -> tuple[CodexModel, ...]:
    """Verify the same isolation as a real request, without starting inference."""
    with open_session(cancelled=cancelled or Event(), timeout=30) as session:
        return _read_models(session.rpc)
