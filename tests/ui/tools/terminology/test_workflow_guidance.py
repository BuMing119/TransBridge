"""State-specific actions and the draft/effective boundary remain visible together."""

from threading import Event
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from tests.ui.tools.terminology import test_workflow_routes as workflow_tests
from tests.ui.tools.terminology.test_workflow_routes import _wait
from transbridge.ui.tools.terminology.asset_snapshot import WorkbenchAssets

project_runtime = workflow_tests.project_runtime
workbench = workflow_tests.workbench


def _assets(*, draft=False, version=False, complete="full", freshness="current", review=0, conflicts=0):
    return WorkbenchAssets(
        draft=SimpleNamespace(decisions=()) if draft else None,
        version_ref=SimpleNamespace(version_id="published-1") if version else None,
        build=SimpleNamespace(completeness=complete, freshness=freshness),
        review_counts=SimpleNamespace(review_required_terms=review, unresolved_conflicts=conflicts),
    )


@pytest.mark.parametrize(
    "assets,action,explanation",
    [
        (_assets(), "build", "提取或导入术语"),
        (_assets(version=True), "edit", ""),
        (_assets(draft=True, complete="partial", review=2), "build", "重新提取"),
        (_assets(draft=True, freshness="stale", conflicts=1), "build", "重新提取"),
        (_assets(draft=True, conflicts=2, review=3), "conflicts", "请选择冲突项"),
        (_assets(draft=True, review=3), "review", "已有决定不同"),
        (_assets(draft=True), "publish", "应用后"),
        (_assets(draft=True, version=True), "publish", "应用后"),
    ],
)
def test_only_the_next_required_action_is_primary(workbench, assets, action, explanation):
    window, _harness = workbench
    window._workflow.render(assets)
    terms = window.terms_view
    actions = {
        "build": window.build_view.build_button,
        "edit": terms.workflow.edit_button,
        "conflicts": terms.attention_button,
        "review": terms.review_button,
        "publish": terms.workflow.publish_button,
    }
    expected = [] if action == "edit" else [action]
    assert [
        key
        for key, button in actions.items()
        if not button.isHidden() and button.property("tbTerminologyPrimary") and button.isVisibleTo(terms)
    ] == expected
    assert not terms.workflow.isHidden()
    assert terms.workflow.detail.isHidden() is (not explanation)
    if explanation:
        assert explanation in terms.workflow.detail.text()
        assert explanation in window.versions_view.draft_status.text()
    else:
        assert terms.workflow.detail.text() == ""
        assert terms.workflow.title.text() == window.versions_view.draft_status.text() == "项目术语已生效"
    assert terms.workflow.publish_button.isHidden() is (action != "publish")
    assert terms.workflow.publish_button.isEnabled() is (action == "publish")
    assert window.versions_view.continue_button.isHidden() is (action == "publish")


@pytest.mark.parametrize("entry", ["terms", "versions"])
def test_switching_content_explains_what_is_edited_and_when_it_takes_effect(workbench, layout_app, entry):
    window, harness = workbench
    harness.build()
    published = harness.publish()
    window._bind_existing_assets()
    _wait(lambda: window._workflow.state is not None and window._workflow.state.has_version)
    window.show()
    settle_layout(layout_app)
    terms = window.terms_view
    terms.browse_button.click()
    assert terms.content_context.isHidden()
    if entry == "versions":
        window.workspace.set_current_index(1)
        QTest.mouseClick(window.versions_view.continue_button, Qt.MouseButton.LeftButton)
    else:
        window._workflow.edit_current()
    _wait(lambda: window._workflow.state.has_draft and window.draft_model.rowCount() == 1)
    assert terms.content_context.isHidden()
    assert terms.editor_dialog.isVisible()
    assert terms.workflow.title.text() == "结果已就绪，可以应用"
    assert "应用" in terms.workflow.detail.text()
    project_id, variant_id = harness.context.project_id, harness.context.variant_id
    assert harness.repository.effective_version(project_id, variant_id).ref == published.ref
    QTest.mouseClick(terms.effective_button, Qt.MouseButton.LeftButton)
    assert terms.content_context.isHidden()
    window.schemes_view.source_action.trigger()
    assert terms.pages.currentWidget() is terms.source_browser
    assert terms.content_context.isHidden()
    assert terms.source_browser.description.isVisible()


@pytest.mark.parametrize(
    "assets,page",
    [
        (_assets(draft=True, freshness="stale"), 0),
        (_assets(draft=True, conflicts=2), 2),
        (_assets(draft=True, review=3), 1),
    ],
)
def test_version_page_routes_to_the_blocking_step_without_building_or_publishing(workbench, layout_app, assets, page):
    window, harness = workbench
    original = harness.build()
    original_request = harness.submit.request
    window._workflow.render(assets)
    window.draft_view.filters.search.setText("unrelated search")
    window.workspace.set_current_index(1)
    window.show()
    settle_layout(layout_app)
    QTest.mouseClick(window.versions_view.continue_button, Qt.MouseButton.LeftButton)
    assert window.workspace.pages.currentWidget() is window.terms_view
    assert window.terms_view.pages.currentIndex() == page
    if window._workflow.state.next_action == "build":
        assert window.terms_view.build_details_button.isChecked()
    elif window._workflow.state.next_action == "review":
        assert window.draft_view.filters.search.text() == ""
        assert window.terms_view.editor_dialog.isVisible()
    else:
        assert window.terms_view.conflict_dialog.isVisible()
    project_id, variant_id = harness.context.project_id, harness.context.variant_id
    assert harness.repository.active_draft(project_id, variant_id).ref == original.ref
    assert harness.repository.effective_version(project_id, variant_id) is None
    assert harness.submit.request is original_request


def test_saving_explains_the_publish_blocker_until_the_write_finishes(workbench, layout_app):
    window, harness = workbench
    draft = harness.build()
    window._bind_existing_assets()
    _wait(lambda: window._workflow.state is not None and window._workflow.state.can_publish)
    window.show()
    release = Event()

    def save():
        assert release.wait(3)
        return harness.commands.apply_decision(
            "change_translation", harness.context, term_id=draft.decisions[0].term_id, translation="新译名"
        )

    try:
        window._run_draft_command(save)
        settle_layout(layout_app)
        assert not window.terms_view.workflow.publish_button.isEnabled()
        assert not window.versions_view.publish_button.isEnabled()
        assert "正在保存" in window.terms_view.workflow.title.text()
        assert "完成后可以应用" in window.terms_view.workflow.detail.text()
        assert "正在保存" in window.versions_view.draft_status.text()
        assert window.versions_view.continue_button.isHidden()
    finally:
        release.set()
        _wait(lambda: window._draft_writes.pending_count == 0)
    _wait(lambda: window.terms_view.workflow.publish_button.isEnabled())
    assert "正在保存" not in window.terms_view.workflow.title.text()
    project_id, variant_id = harness.context.project_id, harness.context.variant_id
    assert harness.repository.active_draft(project_id, variant_id).decisions[0].translation == "新译名"
    assert harness.repository.effective_version(project_id, variant_id) is None


@pytest.mark.parametrize("width", [920, 1180])
def test_guidance_and_required_actions_fit_the_supported_narrow_window(workbench, layout_app, width):
    window, _harness = workbench
    window._workflow.render(_assets(draft=True, version=True, review=13, conflicts=8))
    window.resize(width, 620)
    window.show()
    settle_layout(layout_app)
    terms = window.terms_view
    terms.browse_button.click()
    for button, expected in ((terms.all_terms_button, "未发布草稿"), (terms.attention_button, "草稿中的异译")):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        settle_layout(layout_app)
        assert expected in terms.content_context.text()
        assert window.width() == width
        for widget in (terms.workflow, terms.content_context, terms.review_button, terms.attention_button, terms.pages):
            host = widget.window()
            if not widget.isVisible():
                continue
            top_left = widget.mapTo(host, QPoint())
            assert top_left.x() >= 0 and top_left.y() >= 0
            assert top_left.x() + widget.width() <= host.width()
            assert top_left.y() + widget.height() <= host.height()
        for label in (terms.workflow.title, terms.workflow.detail, terms.content_context):
            if label.isVisible():
                assert label.height() >= label.heightForWidth(label.width())
        assert not terms.review_button.geometry().intersects(terms.attention_button.geometry())
    window.workspace.set_current_index(1)
    settle_layout(layout_app)
    versions = window.versions_view
    assert versions.draft_status.height() >= versions.draft_status.heightForWidth(versions.draft_status.width())
    controls = (versions.continue_button, versions.publish_button, versions.discard_button)
    for button in controls:
        host = versions.window()
        top_left = button.mapTo(host, QPoint())
        assert 0 <= top_left.x() <= host.width() - button.width()
        assert 0 <= top_left.y() <= host.height() - button.height()
    assert not controls[0].geometry().intersects(controls[1].geometry())
    assert not controls[1].geometry().intersects(controls[2].geometry())
