# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise the isolated launcher without starting a GUI or touching real local credentials."""

import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.contracts.workbench_api.test_sdk import Endpoint, _client
from transbridge import sdk
from transbridge.sdk import __main__ as cli, _auto
from transbridge.sdk.window_readiness import WindowIssue

_A = "1" * 32
_B = "2" * 32
_LAUNCH = "a" * 32


def _window(identifier=_A, project="Example", **changes):
    return {
        "window_id": identifier,
        "project_id": "id-" + identifier if project else "",
        "project": project,
        "variant_id": "v1" if project else "",
        "variant": "Base" if project else "",
        "source": "Dialog.xml" if project else "",
        "error": "",
        "ticket": "private-ticket-" + identifier,
        **changes,
    }


def _snapshot(window, **changes):
    return {
        **{key: window[key] for key in ("project_id", "project", "variant_id", "variant", "source")},
        "source_id": "source-1",
        "selected_count": 3,
        "editable": True,
        "target_id": "target-1",
        "knowledge_dir": "knowledge/project-22",
        "ready": True,
        "dirty": False,
        "filter": {"search_query": "private-filter"},
        **changes,
    }


@pytest.fixture
def desktop(monkeypatch):
    service = SimpleNamespace(
        discover=Mock(return_value=[]),
        ensure_windows=Mock(return_value=[]),
        request_session=Mock(return_value=_LAUNCH),
        abandon=Mock(),
        connect=Mock(),
    )
    monkeypatch.setitem(sys.modules, "transbridge.sdk._rendezvous", service)
    monkeypatch.setitem(sys.modules, "transbridge.sdk._reservation", service)
    monkeypatch.setitem(sys.modules, "transbridge.sdk._startup", service)
    monkeypatch.setattr(sdk, "connect", service.connect)
    return service


@pytest.fixture
def invoke(monkeypatch, capsys):
    def run(*args, expected=0):
        monkeypatch.setattr(sys, "argv", ["transbridge.sdk", *args])
        if expected:
            with pytest.raises(SystemExit) as exc:
                cli.main()
            assert exc.value.code == expected
        else:
            cli.main()
        out, err = capsys.readouterr()
        assert "private-" not in out + err
        if expected == 2:
            assert err and not out
            return None
        assert not err
        return json.loads(out)

    return run


def test_windows_is_read_only_and_never_discloses_tickets_or_launch_ids(desktop, invoke):
    assert invoke("--windows") == {"windows": []}
    window = _window(launch_id=_LAUNCH, extra="private-state", error="loading")
    desktop.discover.return_value = [window]
    listing = invoke("--windows")
    assert listing["windows"] == [
        {key: window[key] for key in ("window_id", "project_id", "project", "variant_id", "variant", "source", "error")}
    ]
    desktop.ensure_windows.assert_not_called()
    desktop.request_session.assert_not_called()
    desktop.connect.assert_not_called()


def test_auto_starts_only_when_needed_and_verifies_a_fresh_launch_each_time(desktop, invoke):
    blank = _window(project="")
    desktop.ensure_windows.return_value = [blank]
    desktop.request_session.side_effect = [_LAUNCH, "b" * 32]
    state = _snapshot(blank, project_id=None, variant_id=None, source_id=None, knowledge_dir=None)
    peers = [Endpoint(("hello", {}), ("context.snapshot", state)) for _ in range(2)]
    desktop.connect.side_effect = [_client(peer) for peer in peers]
    first = invoke("--auto")
    assert first["launch_id"] == _LAUNCH and first["window_id"] == _A
    assert first["project_id"] is first["knowledge_dir"] is None
    desktop.discover.return_value = [blank]
    second = invoke("--auto", "--project", "New")
    assert second["project_match"] is False and second["warning"] and second["launch_id"] == "b" * 32
    desktop.ensure_windows.assert_called_once_with(desktop.discover)
    assert [call.args for call in desktop.connect.call_args_list] == [(_LAUNCH,), ("b" * 32,)]
    desktop.abandon.assert_not_called()
    assert all(peer.closed and not list(peer.responses) for peer in peers)


@pytest.mark.parametrize("selector", [("--window", _B), ("--project", "对话 剧情")])
def test_multi_window_connects_to_the_exact_target(desktop, invoke, selector):
    window = _window(_B, "对话 剧情")
    desktop.discover.return_value = [_window(), window]
    state = _snapshot(window)
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", state)))
    result = invoke("--auto", *selector)
    desktop.request_session.assert_called_once_with(window)
    desktop.ensure_windows.assert_not_called()
    assert result["launch_id"] == _LAUNCH and result["window_id"] == _B
    for key, value in state.items():
        if key != "filter":
            assert result[key] == value
    if selector[0] == "--project":
        assert result["project_match"] is True
    else:
        desktop.discover.assert_called_once_with(window_id=_B)


@pytest.mark.parametrize(
    ("other", "criteria"),
    [
        (_window(), {"variant": "Review"}),
        (_window(variant="Review"), {"source": "Dialog.esp"}),
        (_window(), {"project": "Example", "variant": "Review", "source": "Dialog.esp"}),
    ],
)
def test_auto_uses_the_named_variant_and_source(desktop, invoke, other, criteria):
    window = _window(_B, variant="Review", source="Dialog.esp")
    desktop.discover.return_value = [other, window]
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", _snapshot(window))))
    args = [arg for key, name in criteria.items() for arg in (f"--{key}", name)]
    result = invoke("--auto", *args)
    assert all(result[f"{key}_match"] is True for key in criteria)
    assert result["window_id"] == _B and "warning" not in result
    desktop.request_session.assert_called_once_with(window)


def test_single_window_warns_about_each_mismatched_target_field(desktop, invoke):
    window = _window()
    desktop.discover.return_value = [window]
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", _snapshot(window))))
    result = invoke("--auto", "--project", "Example", "--variant", "Review", "--source", "Dialog.esp")
    assert result["project_match"] is True and result["variant_match"] is result["source_match"] is False
    assert result["warning"] == "唯一窗口与匹配条件不符。"
    assert result["source"] == "Dialog.xml" and result["variant"] == "Base"


@pytest.mark.parametrize(
    ("windows", "args", "error"),
    [
        ([], ("--window", _A), "WINDOW_NOT_FOUND"),
        ([_window()], ("--window", _B), "WINDOW_NOT_FOUND"),
        ([_window(), _window(_B)], (), "AMBIGUOUS_WINDOW"),
        ([_window(), _window(_B)], ("--project", "Example"), "AMBIGUOUS_WINDOW"),
        ([_window(), _window(_B)], ("--project", "example"), "NO_MATCHING_WINDOW"),
        ([_window(), _window(_B)], ("--project", "Exam"), "NO_MATCHING_WINDOW"),
        ([_window(), _window(_B)], ("--source", "dialog.xml"), "NO_MATCHING_WINDOW"),
        ([_window(), _window(_B)], ("--variant", "Base", "--source", "Dialog.xml"), "AMBIGUOUS_WINDOW"),
        (
            [_window(), _window(_B, variant="Review", source="Dialog.esp")],
            ("--project", "Example", "--source", "Dialog.esp", "--variant", "Base"),
            "NO_MATCHING_WINDOW",
        ),
    ],
)
def test_missing_or_ambiguous_target_never_starts_or_connects(desktop, invoke, windows, args, error):
    desktop.discover.return_value = windows
    result = invoke("--auto", *args, expected=1)
    assert result["error"] == error and result["message"] and "launch_id" not in result
    assert "请" not in result["message"] and "--window" not in result["message"]
    assert [item["window_id"] for item in result["windows"]] == [item["window_id"] for item in windows]
    desktop.ensure_windows.assert_not_called()
    desktop.request_session.assert_not_called()
    desktop.connect.assert_not_called()


def test_auto_waits_for_selected_window_and_uses_updated_ticket(desktop, invoke, monkeypatch):
    window = _window(ticket="private-new")
    desktop.discover.side_effect = [[_window(error=WindowIssue.VIEW_PENDING.value)], [window]]
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", _snapshot(window))))
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    assert invoke("--auto")["window_id"] == _A
    desktop.request_session.assert_called_once_with(window)


def test_wait_is_bounded_and_never_substitutes_another_window(desktop, invoke, monkeypatch):
    loading = _window(error=WindowIssue.PROJECT_LOADING.value)
    desktop.discover.side_effect = [[loading], [_window(_B)], [loading]]
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    assert invoke("--auto", expected=1)["error"] == "WINDOW_NOT_FOUND"
    monkeypatch.setattr(_auto, "_READY_TIMEOUT", 0)
    assert invoke("--auto", expected=1)["error"] == "WINDOW_NOT_READY"
    desktop.ensure_windows.assert_not_called()
    desktop.request_session.assert_not_called()


def test_auto_waits_for_a_loading_project_before_inferring_a_unique_window(desktop, invoke, monkeypatch):
    loading = _window(_B, project="", error=WindowIssue.PROJECT_LOADING.value)
    other, window = _window(), _window(_B, project="Translation")
    desktop.discover.side_effect = [[other, loading], [other, window]]
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", _snapshot(window))))
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    assert invoke("--auto", "--project", "Translation")["window_id"] == _B
    desktop.request_session.assert_called_once_with(window)


def test_unrelated_filter_does_not_block_an_exact_project_match(desktop, invoke):
    window = _window()
    busy = _window(_B, project="Other", error=WindowIssue.VIEW_PENDING.value)
    desktop.discover.side_effect = [[window, busy]]
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", _snapshot(window))))
    assert invoke("--auto", "--project", "Example")["window_id"] == _A
    desktop.request_session.assert_called_once_with(window)


@pytest.mark.parametrize(
    ("after", "error"),
    [
        ([_window(), _window(_B)], "AMBIGUOUS_WINDOW"),
        ([_window(_B)], "WINDOW_NOT_FOUND"),
        ([_window(project="Other"), _window(_B)], "TARGET_CHANGED"),
    ],
)
def test_loading_window_cannot_hide_a_duplicate_or_replace_the_original(desktop, invoke, monkeypatch, after, error):
    loading = _window(_B, project="", error=WindowIssue.PROJECT_LOADING.value)
    desktop.discover.side_effect = [[_window(), loading], after]
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    response = invoke("--auto", "--project", "Example", expected=1)
    assert response["error"] == error and len(response["windows"]) == len(after)
    desktop.request_session.assert_not_called()
    desktop.ensure_windows.assert_not_called()


def test_disappearing_loading_target_cannot_force_a_mismatched_single_window(desktop, invoke, monkeypatch):
    loading = _window(_B, project="", error=WindowIssue.PROJECT_LOADING.value)
    desktop.discover.side_effect = [[_window(), loading], [_window()]]
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    assert invoke("--auto", "--project", "Other", expected=1)["error"] == "NO_MATCHING_WINDOW"
    desktop.request_session.assert_not_called()


def test_failed_project_returns_the_original_reason_without_waiting(desktop, invoke):
    failure = WindowIssue.PROJECT_FAILED.value
    desktop.discover.side_effect = [[_window(error=failure)]]
    response = invoke("--auto", expected=1)
    assert response["error"] == "WINDOW_NOT_READY" and response["message"] == failure
    desktop.request_session.assert_not_called()


def test_changed_target_and_uncertain_launch_do_not_leak_or_retry(desktop, invoke):
    window = _window()
    desktop.discover.return_value = [window]
    desktop.request_session.side_effect = [_LAUNCH, TimeoutError("private-ticket")]
    changed = _snapshot(window, variant_id="another")
    desktop.connect.return_value = _client(Endpoint(("hello", {}), ("context.snapshot", changed)))
    for code in ("TARGET_CHANGED", "UNAVAILABLE"):
        response = invoke("--auto", expected=1)
        assert response["error"] == code and _LAUNCH not in str(response)
    assert desktop.request_session.call_count == 2
    desktop.connect.assert_called_once_with(_LAUNCH)
    desktop.abandon.assert_called_once_with(_A, _LAUNCH)


def test_failed_connect_releases_only_the_unclaimed_launch(desktop, invoke):
    desktop.discover.return_value = [_window()]
    desktop.connect.side_effect = sdk.WorkbenchError("UNAVAILABLE")
    response = invoke("--auto", expected=1)
    assert response["error"] == "UNAVAILABLE" and _LAUNCH not in str(response)
    desktop.abandon.assert_called_once_with(_A, _LAUNCH)


@pytest.mark.parametrize("recover", [True, False])
def test_transient_snapshot_retries_are_bounded_on_the_same_launch(desktop, invoke, monkeypatch, recover):
    window = _window()
    desktop.discover.return_value = [window]
    changed = ("context.snapshot", sdk.WorkbenchError("VIEW_CHANGED"))
    last = ("context.snapshot", _snapshot(window)) if recover else changed
    peer = Endpoint(("hello", {}), changed, changed, last)
    desktop.connect.return_value = _client(peer)
    monkeypatch.setattr(_auto, "sleep", lambda _: None)
    response = invoke("--auto", expected=0 if recover else 1)
    if recover:
        assert response["launch_id"] == _LAUNCH
        desktop.abandon.assert_not_called()
    else:
        assert response["error"] == "VIEW_CHANGED" and "launch_id" not in response
        desktop.abandon.assert_called_once_with(_A, _LAUNCH)
    assert peer.closed and not list(peer.responses)
    desktop.request_session.assert_called_once_with(window)
    desktop.connect.assert_called_once_with(_LAUNCH)


def test_auto_refuses_to_expose_a_ticket_as_a_launch(desktop, invoke):
    ticket = "c" * 32
    desktop.discover.return_value = [_window(ticket=ticket)]
    desktop.request_session.return_value = ticket
    result = invoke("--auto", expected=1)
    assert result["error"] == "INVALID_RESPONSE" and ticket not in str(result)
    desktop.connect.assert_not_called()
    desktop.abandon.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        ("--auto", "example.py"),
        ("--windows", "example.py"),
        ("--auto", "--window", "partial"),
        ("--auto", "--window", _B, "--project", "Example"),
        ("--auto", "--project", " "),
        ("--auto", "--variant", " "),
        ("--auto", "--source", ""),
        ("--auto", "--window", _B, "--variant", "Review"),
        ("--auto", "--window", _B, "--source", "Dialog.esp"),
        ("--windows", "--project", "Example"),
        ("--windows", "--source", "Dialog.esp"),
        ("--launch", _LAUNCH, "--variant", "Review"),
        ("--launch", _LAUNCH, "--auto"),
        ("--launch", _LAUNCH),
    ],
)
def test_invalid_arguments_rejected_before_discovery(desktop, invoke, args):
    invoke(*args, expected=2)
    desktop.discover.assert_not_called()


def test_expired_launch_has_a_structured_error_and_never_redirects_script(desktop, tmp_path, monkeypatch, capsys):
    script = tmp_path / "operation.py"
    script.write_text(
        "from transbridge import sdk\n"
        "print('script entered')\n"
        "error = sdk.WorkbenchError('BINDING_EXPIRED', '工作台会话已失效。')\n"
        "error.operation_id = 'original'\n"
        "raise error\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["transbridge.sdk", "--launch", _LAUNCH, str(script)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == ["script entered"]
    assert json.loads(err) == {
        "error": "BINDING_EXPIRED",
        "operation_id": "original",
        "retryable": False,
        "message": "工作台会话已失效。",
    }
    desktop.discover.assert_not_called()
    assert sdk._launch_id is None


def test_launch_keeps_script_arguments_and_restores_context_on_failure(desktop, tmp_path, monkeypatch):
    script = tmp_path / "test.py"
    script.write_text(
        "import sys\nfrom transbridge import sdk\n"
        f"assert sdk._launch_id == {_LAUNCH!r}\n"
        "assert sys.argv[1:] == ['--auto', '--window', 'x']\n"
        "raise RuntimeError('script error')\n",
        encoding="utf-8",
    )
    argv = ["transbridge.sdk", "--launch", _LAUNCH, str(script), "--auto", "--window", "x"]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(sdk, "_launch_id", None)
    with pytest.raises(RuntimeError, match="script error"):
        cli.main()
    assert sys.argv is argv and sdk._launch_id is None
    desktop.discover.assert_not_called()
