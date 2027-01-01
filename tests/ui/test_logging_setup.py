from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest

from transbridge import __version__
from transbridge.application.security.diagnostic_logging import diagnostic_credentials
from transbridge.ui import app as app_module


@pytest.fixture
def isolated_logging(monkeypatch, tmp_path):
    root = logging.getLogger()
    original_handlers = [(handler, handler.filters[:]) for handler in root.handlers]
    original_level = root.level
    for handler, _filters in original_handlers:
        root.removeHandler(handler)
    monkeypatch.setattr(app_module, "_file_log_handler", None)
    monkeypatch.setattr(app_module.ParatranzConfig, "get_data_dir", lambda: str(tmp_path))
    try:
        yield root
    finally:
        for handler in root.handlers[:]:
            root.removeHandler(handler)
        app_module._close_logging()
        root.setLevel(original_level)
        # Pytest reuses its capture handlers after the GUI has attached console filters.
        for handler, filters in original_handlers:
            handler.filters[:] = filters
            root.addHandler(handler)


def _log_text(tmp_path: Path) -> str:
    (log_file,) = (tmp_path / "log" / "application").glob("*/runtime.log")
    return log_file.read_text(encoding="utf-8")


@pytest.mark.parametrize("preconfigured", [False, True])
def test_setup_writes_immediately_with_or_without_existing_handlers(isolated_logging, tmp_path, preconfigured):
    root = isolated_logging
    # Pytest reinstalls capture handlers between fixture setup and the test call.
    for handler in root.handlers[:]:
        root.removeHandler(handler)
    console = io.StringIO()
    existing = logging.StreamHandler(console)
    if preconfigured:
        root.addHandler(existing)
        root.setLevel(logging.CRITICAL)

    app_module._setup_logging()
    logging.getLogger("transbridge.test.logging").debug("debug event")
    logging.getLogger("transbridge.test.logging").error("writeback failed")

    text = _log_text(tmp_path)
    assert f"TransBridge {__version__} GUI logging initialized:" in text
    assert str(tmp_path / "log") in text
    assert "debug event" in text
    assert "writeback failed" in text
    if preconfigured:
        assert existing in root.handlers
        assert "writeback failed" in console.getvalue()
        assert not console.closed


def test_repeated_setup_reuses_file_without_duplicate_records(isolated_logging, tmp_path):
    app_module._setup_logging()
    original = app_module._file_log_handler
    app_module._setup_logging()
    app_module._setup_logging()
    logging.getLogger("transbridge.test.logging").warning("one warning")

    assert app_module._file_log_handler is original
    assert [handler for handler in isolated_logging.handlers if isinstance(handler, logging.FileHandler)] == [original]
    text = _log_text(tmp_path)
    assert text.count("one warning") == 1
    assert text.count("GUI logging initialized:") == 1


def test_setup_closes_owned_handler_when_data_directory_changes(isolated_logging, monkeypatch, tmp_path):
    app_module._setup_logging()
    previous = app_module._file_log_handler
    changed_directory = tmp_path / "changed"
    monkeypatch.setattr(app_module.ParatranzConfig, "get_data_dir", lambda: str(changed_directory))

    app_module._setup_logging()
    logging.getLogger("transbridge.test.logging").warning("new directory event")

    assert previous.stream is None
    assert previous not in isolated_logging.handlers
    assert "new directory event" in _log_text(changed_directory)
    assert "new directory event" not in _log_text(tmp_path)


def test_file_logging_retains_credential_protection(isolated_logging, tmp_path):
    console = io.StringIO()
    isolated_logging.addHandler(logging.StreamHandler(console))
    app_module._setup_logging()
    with diagnostic_credentials("opaque-test-credential"):
        try:
            raise RuntimeError("provider rejected opaque-test-credential")
        except RuntimeError:
            logging.getLogger("transbridge.test.logging").exception("request failed: api_key=secret-test-value")

    text = _log_text(tmp_path) + console.getvalue()
    assert "opaque-test-credential" not in text
    assert "secret-test-value" not in text
    assert "RuntimeError" in text
    assert "request failed" in text


def test_unavailable_log_root_does_not_prevent_startup(isolated_logging, tmp_path):
    (tmp_path / "log").write_text("reserved", encoding="utf-8")
    app_module._setup_logging()
    assert app_module._file_log_handler is None
    assert (tmp_path / "log").read_text(encoding="utf-8") == "reserved"


def test_early_failure_releases_log_lease_and_restores_hook(isolated_logging, tmp_path, monkeypatch):
    def fail(_options):
        raise RuntimeError("unavailable")

    previous = app_module.sys.excepthook
    monkeypatch.setattr(app_module, "build_runtime", fail)
    with pytest.raises(RuntimeError, match="unavailable"):
        app_module._run_window(None, None, None, None)
    assert app_module.sys.excepthook is previous
    assert app_module.log_root() is None
    assert app_module._file_log_handler is None


def test_provider_debug_payloads_do_not_duplicate_deletable_conversations(isolated_logging, tmp_path):
    console = io.StringIO()
    isolated_logging.addHandler(logging.StreamHandler(console))
    app_module._setup_logging()
    for source in ("openai._base_client", "anthropic._base_client", "httpcore.http11", "urllib3.connectionpool"):
        logging.getLogger(source).debug("request options: %s", {"body": "private-message-body"})
    assert "private-message-body" not in _log_text(tmp_path) + console.getvalue()


def test_log_write_failure_cannot_dump_sensitive_arguments_to_stderr(isolated_logging, monkeypatch, capsys):
    from transbridge.application.local_logs.runtime import logging_incomplete

    app_module._setup_logging()

    def full(_message):
        raise OSError("disk full")

    monkeypatch.setattr(app_module._file_log_handler.stream, "write", full)
    with diagnostic_credentials("opaque-private-value"):
        logging.getLogger("transbridge.test.logging").error("failed: %s", "opaque-private-value")
    assert logging_incomplete()
    assert "opaque-private-value" not in capsys.readouterr().err
