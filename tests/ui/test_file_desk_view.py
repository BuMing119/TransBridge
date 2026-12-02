from dataclasses import replace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QPushButton, QScrollArea
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.ui.foundation.components import SemanticState
from transbridge.ui.shell.file_desk_view import FileDeskSourceChoice, FileDeskState, FileDeskView
from transbridge.ui.shell.start_center import RecentProjectViewState


@pytest.fixture
def desk(layout_app):
    widget = FileDeskView()
    widget.resize(820, 640)
    widget.show()
    settle_layout(layout_app)
    yield widget
    widget.close()
    widget.deleteLater()


def button(desk, action):
    return desk.findChild(QPushButton, "fileDesk_" + action)


def bounds(widget, relative_to):
    return widget.rect().translated(widget.mapTo(relative_to, QPoint()))


def test_empty_desk_opens_a_source_with_keyboard(desk):
    requests = []
    desk.requested.connect(requests.append)
    title = desk.findChild(QLabel, "fileDeskTitle")
    assert title.text() == desk.accessibleName() == "文件翻译"
    assert abs(bounds(title, desk).center().y() - bounds(desk._brand_tile, desk).center().y()) <= 1
    assert "单文件快速翻译、沿用与导出" not in [label.text() for label in desk.findChildren(QLabel)]
    visible_buttons = {b.objectName(): b.text() for b in desk.findChildren(QPushButton) if b.isVisible()}
    assert visible_buttons == {"fileDesk_settings": "设置", "fileDesk_source": "选择源文件…"}
    assert not button(desk, "ai").isEnabled()
    assert desk._source_card.property("fileDeskEmpty") is True
    source = button(desk, "source")
    source.setFocus()
    QTest.keyClick(source, Qt.Key.Key_Space)
    assert requests == ["source"]


def test_empty_desk_shows_recent_files_and_theme_toggle(desk, layout_app):
    recent = (
        RecentProjectViewState(
            project_key="p1",
            name="Remiel",
            path="D:/Projects/Remiel/project.sqlite3",
            available=True,
            source_name="Remiel.esp",
            total=120,
            translated=60,
        ),
        RecentProjectViewState(
            project_key="p2",
            name="Missing",
            path="D:/Projects/Missing/project.sqlite3",
            available=False,
            reason="目录不可用",
        ),
    )
    desk.set_state(FileDeskState(recent_projects=recent, theme_switch_available=True))
    settle_layout(layout_app)
    assert button(desk, "theme").isVisible()
    assert desk._recent_list.isVisible()
    assert desk._recent_list._list.count() == 1
    opened = []
    desk.recent_project_requested.connect(opened.append)
    item = desk._recent_list._list.item(0)
    desk._recent_list._list.setCurrentItem(item)
    QTest.keyClick(desk._recent_list._list, Qt.Key.Key_Return)
    assert opened == ["D:/Projects/Remiel/project.sqlite3"]


def test_recent_files_share_the_five_most_recent_available_projects(desk):
    recent = (
        RecentProjectViewState("a", "Alpha", "/a", True),
        RecentProjectViewState("b", "Bravo", "/b", True, updated_at="invalid"),
        RecentProjectViewState("c", "Charlie", "/c", True, updated_at="2026-12-01T09:00:00Z"),
        RecentProjectViewState("d", "Delta", "/d", True, updated_at="2026-12-01T17:00:00+08:00"),
        RecentProjectViewState("e", "Echo", "/e", True, updated_at="2026-12-01T13:15:00+03:00"),
        RecentProjectViewState("f", "Foxtrot", "/f", False, reason="目录不可用", updated_at="2026-12-02T00:00:00Z"),
        RecentProjectViewState("z", "Zulu", "/z", True, updated_at="2026-12-01T07:40:00-04:00"),
    )
    expected_order = ["Zulu", "Echo", "Charlie", "Delta", "Alpha"]
    state = FileDeskState(recent_projects=recent)
    desk.set_state(state)

    recent_list = desk._recent_list._list
    assert desk._recent_list.isVisible()
    assert [recent_list.item(i).text() for i in range(recent_list.count())] == expected_order

    desk.set_state(replace(state, source_name="Current.esp"))
    assert desk._recent_menu_button.isVisible()
    assert [action.text() for action in desk._recent_menu.actions()] == expected_order


def test_controls_follow_source_and_remote_capabilities(desk):
    state = FileDeskState(source_name="Remiel.esp", source_summary="12 条原文", total_count=12)
    desk.set_state(state)
    requests = []
    desk.requested.connect(requests.append)
    for action in ("project", "ai", "import", "export", "settings", "open_workbench"):
        assert button(desk, action).isVisible()
        button(desk, action).click()
    assert requests == ["project", "ai", "import", "export", "open_settings", "open_workbench"]
    assert not button(desk, "upload").isEnabled()
    assert not button(desk, "clear_project").isVisible()
    assert desk._cloud_hint.isVisible() and "账号" in desk._cloud_hint.text()
    assert desk._import_card._detail_label.isHidden()
    formats = desk._import_card.toolTip()
    assert all(kind in formats for kind in ("旧版插件", "EET", "SST", "XML", "JSON", "Strings"))

    state = replace(state, connected=True, reference_name="donor.xml")
    desk.set_state(state)
    assert desk._import_card._detail_label.isVisible()
    assert desk._import_card._detail_label.text() == "上次使用：donor.xml"
    assert "donor.xml" in desk._import_card.toolTip()
    assert not button(desk, "download").isEnabled()
    assert "账号" not in desk._cloud_hint.text() and "项目" in desk._cloud_hint.text()

    state = replace(state, project_name="Remiel 中文", disabled_actions=frozenset({"upload"}))
    desk.set_state(state)
    assert button(desk, "download").isEnabled()
    assert button(desk, "clear_project").isVisible() and button(desk, "clear_project").isEnabled()
    assert not button(desk, "upload").isEnabled()
    assert not desk._cloud_hint.isVisible()

    button(desk, "clear_project").click()
    assert requests[-1] == "clear_project"

    desk.set_state(replace(state, project_name="", reference_name="", connected=False))
    assert not button(desk, "download").isEnabled()
    assert not button(desk, "clear_project").isVisible()
    assert desk._project.full_text == "未选择"
    assert desk._import_card._detail_label.isHidden()
    assert desk._import_card.toolTip() == formats


def test_progress_and_primary_emphasis_shift_with_translations(desk):
    desk.set_state(
        FileDeskState(
            source_name="Remiel.esp",
            source_summary="Bethesda 插件 · 100 条原文",
            total_count=100,
            translated_count=0,
            ai_model="deepseek-chat",
        )
    )
    assert desk._progress_box.isVisible()
    assert desk._progress_numbers.full_text == "0 / 100 条已翻译 · 0%"
    assert desk._details._export_detail.text() == "当前尚无译文"
    assert "XT / EET / ParaTranz" in button(desk, "export").toolTip()
    assert button(desk, "ai").property("fileDeskEmphasized") is True
    assert button(desk, "export").property("tbSemanticState") == SemanticState.DEFAULT.value
    assert desk._ai_card._detail_label.text() == "待翻译 100 条 · 当前模型：deepseek-chat"

    desk.set_state(
        FileDeskState(
            source_name="Remiel.esp",
            source_summary="Bethesda 插件 · 100 条原文",
            total_count=100,
            translated_count=45,
            proofread_count=10,
            dirty=True,
        )
    )
    assert desk._progress_numbers.full_text == "45 / 100 条已翻译 · 45%"
    assert desk._details._export_detail.text() == "已有 45 / 100 条译文"
    assert desk._dirty_badge.isVisible()
    assert button(desk, "ai").property("fileDeskEmphasized") is False
    assert button(desk, "export").property("tbSemanticState") == SemanticState.PRIMARY.value


def test_ai_card_hides_empty_details_and_shows_only_known_progress_or_model(desk):
    state = FileDeskState(source_name="Remiel.esp", total_count=10)
    detail = desk._ai_card._detail_label
    desk.set_state(state)
    assert detail.isHidden() and detail.text() == ""
    desk.set_state(replace(state, translated_count=10))
    assert detail.isVisible() and detail.text() == "已全部翻译"
    desk.set_state(replace(state, ai_model="test-model"))
    assert detail.text() == "当前模型：test-model"
    desk.set_state(state)
    assert detail.isHidden() and detail.text() == ""


def test_busy_desk_blocks_file_actions_and_displays_status(desk):
    state = FileDeskState(source_name="Remiel.esp", busy=True, status="正在读取文件…")
    desk.set_state(state)
    assert desk._status.isVisible() and desk._status.text() == state.status
    assert not button(desk, "source").isEnabled()
    assert not button(desk, "ai").isEnabled()
    desk.set_state(FileDeskState())
    assert not desk._status.isVisible()
    assert button(desk, "source").isEnabled()


def test_narrow_desk_exposes_long_values_and_all_operations(desk, layout_app):
    long_name = "A_very_long_filename_" * 14 + ".esp"
    desk.set_state(
        FileDeskState(
            source_name=long_name,
            source_path=f"D:/Mods/{long_name}",
            total_count=20,
            translated_count=5,
            reference_name=long_name,
            connected=True,
            project_name=long_name,
        )
    )
    desk.resize(320, 400)
    settle_layout(layout_app)
    scroll = desk.findChild(QScrollArea)
    assert desk.width() == 320 and scroll.horizontalScrollBar().maximum() == 0
    assert long_name in desk._import_card.toolTip() and desk._source.accessibleDescription() == long_name
    title = bounds(desk.findChild(QLabel, "fileDeskTitle"), desk)
    assert desk.rect().contains(title) and title.bottom() < bounds(button(desk, "source"), desk).top()
    ai = bounds(button(desk, "ai"), desk)
    import_btn = bounds(button(desk, "import"), desk)
    export = bounds(button(desk, "export"), desk)
    project = bounds(button(desk, "project"), desk)
    cloud_actions = ("upload", "download")
    assert ai.bottom() < import_btn.top()
    assert import_btn.bottom() < export.top()
    assert export.bottom() < project.top()
    assert project.bottom() < min(bounds(button(desk, key), desk).top() for key in cloud_actions)
    for action in ("source", "ai", "import", "export", "project", *cloud_actions):
        target = button(desk, action)
        scroll.ensureWidgetVisible(target, 0, 0)
        settle_layout(layout_app)
        assert scroll.viewport().rect().contains(bounds(target, scroll.viewport())), action
    assert scroll.verticalScrollBar().value() > 0


def test_wide_desk_groups_actions_and_constrains_the_reading_width(desk, layout_app):
    desk.set_state(
        FileDeskState(
            source_name="Remiel.esp",
            total_count=50,
            translated_count=10,
            connected=True,
            project_name="Remiel",
        )
    )
    desk.resize(1920, 1000)
    settle_layout(layout_app)
    ai = bounds(button(desk, "ai"), desk)
    import_btn = bounds(button(desk, "import"), desk)
    export = bounds(button(desk, "export"), desk)
    project = bounds(button(desk, "project"), desk)
    cloud = [bounds(button(desk, key), desk) for key in ("upload", "download")]
    assert ai.right() < import_btn.left()
    assert ai.top() == import_btn.top() and ai.height() == import_btn.height()
    assert max(ai.bottom(), import_btn.bottom()) < export.top()
    assert export.bottom() < project.top()
    assert project.right() < min(rect.left() for rect in cloud)
    content = [ai, import_btn, export, project, *cloud, bounds(button(desk, "source"), desk)]
    assert all(desk.rect().contains(rect) for rect in content)
    left = min(rect.left() for rect in content)
    right = max(rect.right() for rect in content)
    assert (right - left) <= 900
    assert left > desk.width() // 5 and right < desk.width() * 4 // 5


def test_source_switcher_and_recent_submenu_for_multi_source_projects(desk):
    sources = (
        FileDeskSourceChoice("k1", "Glenmoril.esm", 13317, active=True),
        FileDeskSourceChoice("k2", "Vigilant.esm", 9500, active=False),
        FileDeskSourceChoice("k3", "Unslaad.esm", 4200, active=False),
    )
    recent = (
        RecentProjectViewState(
            project_key="p1",
            name="Vicn四部曲",
            path="D:/Projects/Vicn/project.sqlite3",
            available=True,
            active=True,
            source_name="Glenmoril.esm 等 3 个文件",
            sources=(
                ("Glenmoril.esm", "Glenmoril.esm"),
                ("Vigilant.esm", "Vigilant.esm"),
                ("Unslaad.esm", "Unslaad.esm"),
            ),
        ),
        RecentProjectViewState(
            project_key="p2",
            name="Single",
            path="D:/Projects/Single/project.sqlite3",
            available=True,
            source_name="Single.esp",
            sources=(("Single.esp", "Single.esp"),),
        ),
    )
    desk.set_state(
        FileDeskState(
            source_name="Glenmoril.esm",
            active_source_id="Glenmoril.esm",
            project_title="Vicn四部曲",
            project_sources=sources[:1],
            total_count=13317,
            translated_count=100,
            recent_projects=recent,
        )
    )
    assert not button(desk, "source_switcher").isVisible()

    desk.set_state(
        FileDeskState(
            source_name="Glenmoril.esm",
            active_source_id="Glenmoril.esm",
            project_title="Vicn四部曲",
            project_sources=sources,
            total_count=13317,
            translated_count=100,
            recent_projects=recent,
        )
    )
    switcher = button(desk, "source_switcher")
    assert switcher.isVisible() and switcher.text() == "1 / 3"
    actions = desk._source_menu.actions()
    assert len(actions) == 3 and not actions[0].isEnabled() and actions[1].isEnabled()
    slot_requests = []
    desk.source_slot_requested.connect(slot_requests.append)
    actions[1].trigger()
    assert slot_requests == ["k2"]

    recent_actions = desk._recent_menu.actions()
    assert len(recent_actions) == 2
    submenu = recent_actions[0].menu()
    assert submenu is not None and recent_actions[1].menu() is None
    sub_actions = submenu.actions()
    assert len(sub_actions) == 3
    assert sub_actions[0].text().startswith("✓") and not sub_actions[0].isEnabled()
    assert sub_actions[1].isEnabled()
    source_requests = []
    desk.recent_source_requested.connect(lambda p, sid: source_requests.append((p, sid)))
    sub_actions[1].trigger()
    assert source_requests == [("D:/Projects/Vicn/project.sqlite3", "Vigilant.esm")]
