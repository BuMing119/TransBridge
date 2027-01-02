# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Activate a translation version from the workbench, without opening GUI prompts."""

from dataclasses import replace
import logging

from transbridge.application.mod_tasks.types import TaskError

from .workbench_project_ops import admit_navigation, navigation_failure, show_installed

_LOG = logging.getLogger(__name__)


class _Activation:
    """Own completion across the version commit and the subsequent read-only view refresh."""

    def __init__(self, host, done, fail):
        self.host = host
        self._done = done
        self._fail = fail
        self.finished = False

    def fail(self, code, message):
        if not self.finished:
            self.finished = True
            self._fail(code, message)

    def admit(self, check, *, switch_to_variant=None):
        if not admit_navigation(self.host, check, self.fail, switch_to_variant=switch_to_variant):
            return None
        view = self.host.context
        identity = view.active_version_identity
        if identity is None:
            self.fail("PROJECT_REQUIRED", "当前窗口未打开本地工程。")
        elif view.project_installing or view.editable_projection() is None:
            self.fail("BUSY", "当前工程版本尚未就绪。")
        else:
            return identity
        return None

    def installed(self, identity):
        if not self.finished:
            self.finished = True
            show_installed(self.host, identity, self._done, self._fail)

    def refresh_created(self, identity):
        view = self.host.context
        generation = view.project_open_generation

        def failed(code, _message):
            if self.finished:
                return
            if view.project_open_generation == generation and view.active_project_id == identity[0]:
                # If the refresh never started, block editing of the previous version's visible rows.
                # Once started, the native open operation owns its own generation's failure state.
                view.project_view_failed = True
            self.fail(code, "翻译版本已创建，但工作台未能显示新版本。")

        # A late cancellation must not leave the window showing the old version's rows.
        started = self.host.project_coordinator.refresh_created_project(
            identity, lambda _opened: self.installed(identity), failed, interactive=False
        )
        if not started:
            failed("PROJECT_VIEW_REFRESH_PENDING", "")


def create_variant(host, *, name, copy_active, check, done, fail):
    """Create and activate one version through the same command as the version menu."""
    action = _Activation(host, done, fail)
    if not (identity := action.admit(check)):
        return
    name = name.strip()
    if not name or not name.isprintable() or len(name) > 80:
        action.fail("INVALID_ARGUMENT", "版本名称须为 1 到 80 个可显示字符。")
        return
    view = host.context
    if any(item["name"].casefold() == name.casefold() for item in view.project_variants):
        action.fail("VARIANT_NAME_EXISTS", "当前工程已有同名翻译版本。")
        return
    request = replace(host.runtime_context, project_id=identity[0], variant_id=identity[1])
    commands = host.project_commands
    token = None

    def begin():
        nonlocal token
        token = view.begin_project_open()

    def create():
        try:
            if view.authoritative_projection_diverged():
                return TaskError("PROJECTION_AUTHORITY_DIVERGED", "工作台有尚未提交到当前工程版本的修改。")
            check()
        except TaskError as error:
            return error
        return commands.create_variant(name, request, copy_active=copy_active)

    def received(result):
        try:
            if not view.finish_project_open(token):
                action.fail("PROJECT_VIEW_STALE", "工作台已变化，无法确认新版本是否已加载。")
            elif isinstance(result, TaskError):
                if view.active_project_id == identity[0] and view.active_version_identity != identity:
                    view.project_view_failed = True
                action.fail(result.code, result.message)
            elif not result.is_success or result.value is None:
                code = result.diagnostics[0].code if result.diagnostics else "VARIANT_CREATE_FAILED"
                action.fail(code, navigation_failure(code, "无法创建翻译版本。"))
            else:
                action.refresh_created((identity[0], result.value["id"]))
        except Exception:
            _LOG.exception("Could not display the new translation version")
            if view.project_open_generation == token and view.active_project_id == identity[0]:
                view.project_view_failed = True
            action.fail("PROJECT_VIEW_INSTALL_FAILED", "无法确认翻译版本创建结果。")

    started = host.start_foreground_task(
        create,
        message="正在创建翻译版本…",
        before_start=begin,
        on_result=received,
        on_error=lambda _message: received(TaskError("VARIANT_CREATE_FAILED", "无法确认翻译版本创建结果。")),
    )
    if not started:
        action.fail("BUSY", "工作台正忙，未开始创建翻译版本。")


def switch_variant(host, *, variant_id, check, done, fail):
    """Open only a version whose exact ID belongs to this project."""
    action = _Activation(host, done, fail)
    if not (identity := action.admit(check, switch_to_variant=variant_id)):
        return
    if not any(item["id"] == variant_id for item in host.context.project_variants):
        action.fail("VARIANT_NOT_FOUND", "当前工程中没有指定的翻译版本。")
        return
    if variant_id == identity[1]:
        action.installed(identity)
        return
    target = identity[0], variant_id
    started = host.project_coordinator.open_workbench_project(
        *target, check=check, on_success=lambda _opened: action.installed(target), on_failure=action.fail
    )
    if not started:
        action.fail("BUSY", "工作台正忙，未开始切换翻译版本。")
