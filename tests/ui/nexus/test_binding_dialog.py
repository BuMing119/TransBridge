from dataclasses import replace
from types import SimpleNamespace

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, Qt, pyqtSignal
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QRadioButton
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.application.contracts import OperationResult, RequestContext
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.projects.nexus_binding import (
    NexusBindingCommands,
    NexusProjectBinding,
    NexusTarget,
    NexusTrack,
    project_nexus_binding,
)
from transbridge.application.tasks import TaskCancelled
from transbridge.persistence.v2 import ProjectDto, ProjectId, ProjectRef, SchemaEnvelope
from transbridge.ui.nexus.binding_dialog import BindingDialog

_OWNER = NexusAccount(27, "Tester")
_FILE = ModFile("mod1", "f1", "Main")
_VERSION = FileVersion("f1", "v2", "1.7.3")
_SELECTION = Selection(ModPage(10, "mod1", "同名", can_publish=True), _FILE, (_VERSION,), _VERSION)
_TRACK = NexusTrack(10, "mod1", "f1", ("one", "two"))
_TARGET = NexusTarget(11, "mod2", "f2", 28)


class _Project(QObject):
    """Keep the real command's source, revision and permissions checks in the UI tests."""

    project_changed = pyqtSignal()
    project_editability_changed = pyqtSignal()
    workspace_changed = pyqtSignal()
    variant_changed = pyqtSignal(str)
    nexus_binding_changed = pyqtSignal(object)
    project_opening = project_view_failed = False
    terminology_profile_service_factory = None
    generation = 1
    project_name = "同名工程"

    def __init__(self, binding=None):
        super().__init__()
        ref = ProjectRef(ProjectId("demo"))
        data = {
            "sources": [
                {"display_name": "same.esp", "source_id": key, "fingerprint": letter * 64}
                for key, letter in (("one", "a"), ("two", "b"))
            ],
        }
        if binding:
            data["remote_bindings"] = {"nexus": binding.to_dict()}
        self.active_project_id = ref.identity.value
        self.project_revision = 3
        self.active = SimpleNamespace(
            project_ref=ref,
            project_dirty=False,
            project=ProjectDto(SchemaEnvelope(2, ref.kind, self.active_project_id, self.project_revision, data)),
        )
        self.nexus_commands = NexusBindingCommands(self, RequestContext("desktop"))

    @property
    def nexus_binding(self):
        return project_nexus_binding(self.active.project)

    def commit_project_update(self, candidate, revision, context, *, expected_generation):
        assert self.generation == expected_generation
        assert self.project_revision == revision
        assert context.project_id == self.active_project_id
        self.active.project = candidate
        self.project_revision = candidate.envelope.revision
        self.nexus_binding_changed.emit(self.nexus_binding)
        return OperationResult.completed()


class _Queue:
    def __init__(self):
        self.pending = []

    def submit(self, title, work, done, failed):
        self.pending.append((work, done, failed))

    def run(self):
        work, done, failed = self.pending.pop(0)
        try:
            result = work(lambda: False, None)
        except (NexusError, TaskCancelled) as exc:
            failed(str(exc))
        else:
            done(result)


@pytest.fixture
def open_dialog(own_window):
    def create(
        context,
        selection=_SELECTION,
        *,
        account=_OWNER,
        refresh=lambda s: s,
        is_current=lambda: True,
        catalog=None,
        on_settings=None,
        on_browse=lambda: None,
    ):
        jobs = _Queue()
        dialog = BindingDialog(
            None,
            context=context,
            selection=selection,
            account=account,
            jobs=jobs,
            catalog=catalog or (lambda: SimpleNamespace(account=account, refresh=refresh)),
            on_browse=on_browse,
            on_settings=on_settings,
            is_current=is_current,
        )
        own_window(dialog)
        dialog.show()
        return dialog, jobs

    return create


def _click(dialog, text, kind=QPushButton):
    next(b for b in dialog.findChildren(kind) if b.isVisible() and b.text() == text).click()


def _visible_text(dialog):
    return "\n".join(label.text() for label in dialog.findChildren(QLabel) if label.isVisible())


def test_track_foreign_mod_then_explicitly_confirm_all_source_identities(open_dialog):
    context = _Project(NexusProjectBinding(targets=(_TARGET,)))
    upstream = replace(_SELECTION, page=replace(_SELECTION.page, can_publish=False))
    dialog, jobs = open_dialog(context, upstream)
    assert not dialog._save.isEnabled()
    for i in range(2):
        dialog._sources.item(i).setCheckState(Qt.CheckState.Checked)
    dialog._save.click()
    assert context.nexus_binding.tracks == ()
    jobs.run()
    assert context.nexus_binding == NexusProjectBinding((_TRACK,), (_TARGET,))
    confirmation, jobs = open_dialog(context, upstream)
    assert confirmation._save.text() == "确认适配"
    _click(confirmation, "跟踪原版", QRadioButton)
    assert not confirmation._save.isEnabled()
    _click(confirmation, "确认适配", QRadioButton)
    assert "1.7.3" in confirmation._review.text()
    confirmation._save.click()
    jobs.run()
    evidence = context.nexus_binding.tracks[0].evidence
    assert [(e.source_id, e.version_id, e.basis) for e in evidence] == [
        ("one", "v2", "confirmed"),
        ("two", "v2", "confirmed"),
    ]


def test_target_scope_is_selected_by_published_scheme_id_and_source(open_dialog):
    context = _Project(NexusProjectBinding(targets=(_TARGET,)))
    profiles = (
        SimpleNamespace(profile_id="formal", name="正式", latest_published_revision=2),
        SimpleNamespace(profile_id="draft", name="草稿", latest_published_revision=None),
    )
    service = SimpleNamespace(list_profile_summaries=lambda project_id: profiles)
    context.terminology_profile_service_factory = SimpleNamespace(profile_service_for=lambda project_id: service)
    dialog, jobs = open_dialog(context)
    jobs.run()
    _click(dialog, "用作汉化页面", QRadioButton)
    assert dialog._schemes.count() == 2
    dialog._schemes.setCurrentIndex(1)
    dialog._sources.item(1).setCheckState(Qt.CheckState.Checked)
    assert "已选 1 个" in _visible_text(dialog)
    dialog._save.click()
    dialog._save.click()
    jobs.run()
    assert not jobs.pending
    assert context.nexus_binding.targets == (_TARGET, NexusTarget(10, "mod1", "f1", 27, ("two",), "formal"))


def test_unlink_one_side_offline_without_querying_or_narrowing_the_other(open_dialog):
    context = _Project(NexusProjectBinding((_TRACK,), (_TARGET,)))
    dialog, jobs = open_dialog(context, None, account=None, refresh=lambda s: pytest.fail("offline"))
    _click(dialog, "解除…")
    assert "检查更新时会跳过" in _visible_text(dialog)
    assert "已确认的适配版本" not in _visible_text(dialog)
    _click(dialog, "返回")
    assert not jobs.pending and context.nexus_binding.tracks == (_TRACK,)
    _click(dialog, "解除…")
    dialog._save.click()
    jobs.run()
    assert context.nexus_binding == NexusProjectBinding(targets=(_TARGET,))


def test_choose_page_without_chain_then_remove_last_binding_while_offline(open_dialog):
    context = _Project()
    dialog, jobs = open_dialog(context, Selection(_SELECTION.page))
    assert dialog._save.text() == "保存汉化页面"
    assert "在此页面添加新文件" in _visible_text(dialog)
    assert context.nexus_binding is None
    dialog._save.click()
    jobs.run()
    assert context.nexus_binding.targets == (NexusTarget(10, "mod1", None, 27),)
    offline, jobs = open_dialog(context, None, account=None)
    _click(offline, "解除…")
    assert "已发布的文件不受影响" in _visible_text(offline)
    offline._save.click()
    jobs.run()
    assert context.nexus_binding is None


def test_same_named_project_switch_blocks_local_unlink_without_starting_a_job(open_dialog):
    context = _Project(NexusProjectBinding((_TRACK,)))
    dialog, jobs = open_dialog(context, None, account=None)
    _click(dialog, "解除…")
    assert dialog._save.isEnabled()
    context.active_project_id = "another"
    context.project_changed.emit()
    dialog._save.click()
    assert not dialog._save.isEnabled() and not jobs.pending
    assert context.nexus_binding.tracks == (_TRACK,)


@pytest.mark.parametrize("change", ["account", "permission", "file", "project", "unsaved"])
def test_revalidation_failure_preserves_existing_target_and_draft(open_dialog, change):
    context = _Project(NexusProjectBinding(targets=(_TARGET,)))
    valid = True

    def refresh(value):
        nonlocal valid
        if change == "permission":
            return replace(value, page=replace(value.page, can_publish=False))
        if change == "file":
            return replace(value, file=replace(value.file, file_id="f3"))
        if change == "project":
            context.generation += 1
        if change == "account":
            valid = False
        if change == "unsaved":
            context.active.project_dirty = True
        return value

    dialog, jobs = open_dialog(context, refresh=refresh, is_current=lambda: valid)
    _click(dialog, "用作汉化页面", QRadioButton)
    assert "其他账号" in dialog._status.text() and _OWNER.name in dialog._review.text()
    dialog._save.click()
    jobs.run()
    assert context.nexus_binding.targets == (_TARGET,)
    assert dialog._status.text() and dialog.isVisible()
    assert dialog._save.text() == "保存汉化页面"


def test_version_reupload_is_not_equivalent_to_previous_selection(open_dialog):
    context = _Project(NexusProjectBinding((_TRACK,)))
    dialog, jobs = open_dialog(context, refresh=lambda s: replace(s, version=replace(s.version, version_id="v3")))
    _click(dialog, "确认适配", QRadioButton)
    dialog._save.click()
    jobs.run()
    assert not context.nexus_binding.tracks[0].evidence
    assert "原版文件已变化" in dialog._status.text()


def test_narrow_dialog_keyboard_cancel_prevents_late_verification_commit(open_dialog):
    context = _Project()
    dialog, jobs = open_dialog(context)
    dialog.resize(360, 340)
    dialog._sources.setCurrentRow(1)
    dialog._sources.setFocus()
    QApplication.processEvents()
    QTest.keyClick(dialog._sources, Qt.Key.Key_Space)
    assert dialog._save.isEnabled()
    assert dialog.width() <= 360
    assert dialog.rect().contains(dialog._save.mapTo(dialog, dialog._save.rect().bottomRight()))
    dialog._save.click()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    QApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(dialog)
    jobs.run()
    assert context.nexus_binding is None


@pytest.mark.parametrize(("account", "action"), [(None, "连接账号"), (_OWNER, "选择页面")])
def test_empty_state_has_one_next_step_without_unusable_controls(open_dialog, account, action):
    choices = []
    dialog, jobs = open_dialog(
        _Project(),
        None,
        account=account,
        on_settings=lambda: choices.append("连接账号"),
        on_browse=lambda: choices.append("选择页面"),
    )
    assert dialog._sources.isHidden() and dialog._existing.isHidden() and dialog._schemes.isHidden()
    assert not dialog.findChildren(QRadioButton)
    _click(dialog, action)
    assert choices == [action] and not jobs.pending


def test_name_lookup_is_opt_in_read_only_and_shared_across_files_of_one_page(open_dialog):
    target = NexusTarget(10, "mod1", "f2", 27)
    binding = NexusProjectBinding((_TRACK,), (target,))
    context = _Project(binding)
    lookups = []

    def lookup(page_id, *, verify_owner):
        lookups.append((page_id, verify_owner))
        return ModPage(10, "mod1", "霜落城堡")

    catalog = SimpleNamespace(account=_OWNER, lookup=lookup, files=lambda _: (_FILE, ModFile("mod1", "f2", "中文补丁")))
    dialog, jobs = open_dialog(context, None, catalog=lambda: catalog)
    assert not jobs.pending and "霜落城堡" not in _visible_text(dialog)
    _click(dialog, "查页面名称")
    jobs.run()
    assert lookups == [(10, False)]
    visible = _visible_text(dialog)
    assert "霜落城堡 · Main" in visible and "霜落城堡 · 中文补丁" in visible
    assert "f2" not in visible and context.nexus_binding == binding and context.project_revision == 3


def test_long_selected_names_are_literal_details_stay_folded_and_actions_fit(layout_app, open_dialog):
    page = replace(_SELECTION.page, name="<b>霜落城堡</b>" + "城堡汉化更新包" * 7)
    file = replace(_FILE, name="主文件" * 24)
    selected = replace(_SELECTION, page=page, file=file)
    dialog, jobs = open_dialog(_Project(), selected)
    dialog.resize(330, 400)
    settle_layout(layout_app)
    assert "文件编号" not in _visible_text(dialog) and file.name in _visible_text(dialog)
    labels = [label for label in dialog.findChildren(QLabel) if label.text() == page.name]
    assert labels and labels[0].textFormat() == Qt.TextFormat.PlainText
    _click(dialog, "查看详情")
    settle_layout(layout_app)
    assert "文件编号 f1" in _visible_text(dialog)
    assert dialog.width() <= 330 and not dialog._scroll.horizontalScrollBar().isVisible()
    assert dialog.rect().contains(dialog._save.mapTo(dialog, dialog._save.rect().bottomRight()))
    assert not jobs.pending
