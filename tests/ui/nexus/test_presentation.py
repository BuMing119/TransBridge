"""Shared presentation and local navigation behavior in the Nexus workspace."""

from types import SimpleNamespace
from unittest.mock import Mock

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel

from transbridge.ui.nexus.display_names import profile_labels, source_labels
from transbridge.ui.nexus.presentation import PageTitle, badge, human_size, set_badge
from transbridge.ui.nexus.session import NexusSession
from transbridge.ui.nexus.widget import NexusWidget


def test_compact_navigation_preserves_labels_and_restores_icons(own_window):
    tabs = own_window(NexusWidget())
    tabs.resize(1000, 620)
    tabs.show()
    labels = [tabs.tabText(i) for i in range(tabs.count())]
    tabs.show_page("translations")
    for width, compact in ((330, True), (1000, False)):
        tabs.resize(width, 620)
        QApplication.processEvents()
        assert tabs.current_page == "translations"
        for index, label in enumerate(labels):
            assert tabs.tabText(index) == label
            assert tabs.tabIcon(index).isNull() == compact


def test_title_gives_text_priority_when_space_is_short(own_window):
    title = own_window(PageTitle("我的汉化", "language"))
    tile = title.findChild(QLabel, "startBrandTile")
    title.resize(440, 60)
    title.show()
    assert tile.isVisible() and not tile.pixmap().isNull()
    title.resize(82, 100)
    QApplication.processEvents()
    assert not tile.isVisible()


def test_status_keeps_readable_plain_text_and_size_uses_the_most_useful_unit(own_window):
    status = own_window(badge("未连接"))
    set_badge(status, "有更新", "warning")
    assert status.textFormat() == Qt.TextFormat.PlainText
    assert status.text() == "有更新" and status.property("tbSemanticState") == "warning"
    set_badge(status, "已同步", "success")
    assert status.text() == "已同步" and status.property("tbSemanticState") == "success"
    assert [human_size(n) for n in (734, 1024, 1536, 1024**2, 1024**3)] == [
        "734 字节",
        "1 KB",
        "1.5 KB",
        "1 MB",
        "1 GB",
    ]


def test_source_and_profile_choices_use_filenames_and_published_names():
    sources = (
        {"source_id": "aa", "display_name": "A.esp"},
        {"source_id": "bb", "location": "mods/A.esp"},
        {"source_id": "cc"},
    )
    assert source_labels(sources) == {"aa": "A.esp（1）", "bb": "A.esp（2）", "cc": "文件 3"}
    factory = Mock()
    service = factory.profile_service_for.return_value
    service.list_profile_summaries.return_value = [
        SimpleNamespace(profile_id="aa", name="简体中文", latest_published_revision=1),
        SimpleNamespace(profile_id="bb", name="草稿", latest_published_revision=None),
    ]
    assert profile_labels(factory, "one") == {"aa": "简体中文"}
    factory.profile_service_for.assert_called_once_with("one")
    service.list_profile_summaries.assert_called_once_with("one")


def test_stale_profile_replies_do_not_change_names_or_show_errors_after_a_new_visit():
    state = SimpleNamespace(
        jobs=Mock(),
        _names_request=0,
        _profiles={},
        _context=SimpleNamespace(active_project_id="one", terminology_profile_service_factory=Mock()),
    )
    refresh, failed = Mock(), Mock()
    NexusSession.load_profile_names(state, refresh, failed)
    _, _, old_loaded, old_failed = state.jobs.submit.call_args.args
    NexusSession.load_profile_names(state, refresh, failed)
    _, _, loaded, _ = state.jobs.submit.call_args.args
    loaded({"aa": "简体中文"})
    old_loaded({"aa": "旧译名"})
    old_failed("旧请求")
    assert state._profiles == {"aa": "简体中文"}
    refresh.assert_called_once_with()
    failed.assert_not_called()
