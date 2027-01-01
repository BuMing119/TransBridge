"""Exercise the standard Windows build and its offline archive override."""

from io import BytesIO
import os
from pathlib import Path
import secrets
import subprocess
import sys
from uuid import uuid4

import pytest

from installer import workbench_sdk

ARCHIVE = os.environ.get("TRANSBRIDGE_WORKBENCH_PYTHON_ZIP")


def test_build_always_assembles_workbench_runtime_before_collecting_licenses():
    build = (workbench_sdk.ROOT / "build.bat").read_text(encoding="utf-8").lower()
    assert "if defined transbridge_workbench_python_zip" not in build
    assert build.index(r"python installer\workbench_sdk.py") < build.index(r"python installer\collect_licenses.py")


def test_default_build_downloads_and_checks_archive_before_extracting(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TRANSBRIDGE_WORKBENCH_PYTHON_ZIP", raising=False)
    calls = []

    def download(url, *, timeout):
        assert timeout > 0
        calls.append(url)
        return BytesIO(b"unexpected response")

    monkeypatch.setattr(workbench_sdk, "urlopen", download)
    internal = tmp_path / "_internal"
    internal.mkdir()
    with pytest.raises(ValueError, match="python.org"):
        workbench_sdk.assemble(tmp_path)
    assert calls == [workbench_sdk.PYTHON_URL]
    assert not list(internal.iterdir())


def test_failed_download_explains_offline_build_and_does_not_publish(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TRANSBRIDGE_WORKBENCH_PYTHON_ZIP", raising=False)

    def offline(*args, **kwargs):
        raise TimeoutError("offline")

    monkeypatch.setattr(workbench_sdk, "urlopen", offline)
    internal = tmp_path / "_internal"
    internal.mkdir()
    with pytest.raises(RuntimeError, match="TRANSBRIDGE_WORKBENCH_PYTHON_ZIP") as error:
        workbench_sdk.assemble(tmp_path)
    assert isinstance(error.value.__cause__, TimeoutError)
    assert not list(internal.iterdir())


def test_offline_build_rejects_unverified_archive_without_network(tmp_path: Path, monkeypatch):
    archive = tmp_path / "python-3.14.11-embed-amd64.zip"
    archive.write_bytes(b"not an official executable archive")
    monkeypatch.setenv("TRANSBRIDGE_WORKBENCH_PYTHON_ZIP", str(archive))
    monkeypatch.setattr(workbench_sdk, "urlopen", lambda *args, **kwargs: pytest.fail("unexpected download"))
    internal = tmp_path / "_internal"
    internal.mkdir()
    with pytest.raises(ValueError, match="python.org"):
        workbench_sdk.assemble(tmp_path)
    assert list(internal.iterdir()) == []


def test_refuse_to_merge_new_runtime_with_existing_files(tmp_path: Path):
    existing = tmp_path / "_internal/automation"
    existing.mkdir(parents=True)
    sentinel = existing / "keep.txt"
    sentinel.write_bytes(b"previous")
    with pytest.raises(FileExistsError):
        workbench_sdk.assemble(tmp_path, tmp_path / "unused.zip")
    assert sentinel.read_bytes() == b"previous"


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "win32" or not ARCHIVE, reason="set TRANSBRIDGE_WORKBENCH_PYTHON_ZIP on Windows")
def test_embedded_python_runs_sdk_across_processes_and_includes_its_own_license(tmp_path: Path):
    from transbridge.infra.workbench_ipc.pipe import PipeServer
    from transbridge.sdk.protocol import decode_request, encode_response

    payload = tmp_path / "中文 安装路径"
    (payload / "_internal").mkdir(parents=True)
    workbench_sdk.assemble(payload)
    runtime = payload / "_internal/automation"
    assert not (runtime / "transbridge/ui").exists()
    assert not (runtime / "transbridge/application").exists()
    assert not list(runtime.rglob("*.pyc"))
    licenses = payload / "licenses"
    subprocess.run(
        [sys.executable, workbench_sdk.ROOT / "installer/collect_licenses.py", licenses, ""], check=True, timeout=90
    )
    assert (licenses / "Python-automation-LICENSE.txt").read_bytes() == (runtime / "LICENSE.txt").read_bytes()
    assert workbench_sdk.PYTHON_URL in (licenses / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")

    # Inject only a synthetic credential on stdin. The interpreter, SDK,
    # named pipe, authentication and JSON protocol are the shipping ones.
    script = tmp_path / "工作台 读取.py"
    script.write_text(
        "import sys\n"
        "from transbridge import sdk\n"
        "from transbridge.sdk import _discovery\n"
        "_discovery.resolve = lambda _: sys.stdin.buffer.read(32)\n"
        "with sdk.connect() as app:\n"
        "    assert app.context.snapshot().selected_count == 3\n",
        encoding="utf-8",
    )
    launch_id = uuid4().hex
    secret = secrets.token_bytes(32)
    requests = []

    def handle(payload: bytes) -> bytes:
        request = decode_request(payload)
        assert request["grant_id"] == launch_id
        requests.append(request["method"])
        return encode_response(request["request_id"], {"selected_count": 3})

    server = PipeServer(launch_id, secret, handle, on_connect=lambda: None, on_disconnect=lambda: None)
    server.start()
    try:
        subprocess.run(
            [runtime / "python.exe", "-I", "-B", "-m", "transbridge.sdk", "--launch", launch_id, script],
            input=secret,
            cwd=tmp_path,
            check=True,
            timeout=30,
        )
    finally:
        server.close()
    assert requests == ["hello", "context.snapshot"]
