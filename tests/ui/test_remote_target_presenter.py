from transbridge.application.projects import (
    ParaTranzTargetSource,
    ParaTranzTargetStatus,
    ResolvedParaTranzTarget,
)
from transbridge.ui.workbench.remote_target_presenter import RemoteTargetPresenter


def test_remote_target_presenter_distinguishes_unbound_and_mismatch() -> None:
    presenter = RemoteTargetPresenter()
    unbound = presenter.present(
        ResolvedParaTranzTarget(
            None,
            "",
            "https://paratranz.cn",
            7,
            ParaTranzTargetSource.UNBOUND,
            ParaTranzTargetStatus.UNBOUND,
            reason="尚未绑定",
        )
    )
    mismatch = presenter.present(
        ResolvedParaTranzTarget(
            42,
            "Cloud",
            "https://paratranz.cn",
            7,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.ACCOUNT_MISMATCH,
            5,
            "账号不一致",
        )
    )

    available = presenter.present(
        ResolvedParaTranzTarget(
            42,
            "Cloud",
            "https://paratranz.cn",
            7,
            ParaTranzTargetSource.PROJECT_BINDING,
            ParaTranzTargetStatus.AVAILABLE,
            5,
            "",
        )
    )

    assert unbound.action_text == "绑定项目…"
    assert not unbound.can_clear
    assert unbound.project_label == "未绑定 ParaTranz"
    assert unbound.status_label == ""
    assert mismatch.title == "ParaTranz · Cloud"
    assert mismatch.can_clear
    assert mismatch.semantic_state == "error"
    assert mismatch.project_label == "Cloud"
    assert mismatch.status_label == "账号不一致"
    assert available.project_label == "Cloud"
    assert available.status_label == ""
