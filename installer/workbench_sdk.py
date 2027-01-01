"""Assemble the pinned, standalone x64 interpreter after PyInstaller.

The build reads the official archive in memory. An offline build can supply
the identical archive via TRANSBRIDGE_WORKBENCH_PYTHON_ZIP.
"""

import hashlib
from http.client import HTTPException
from io import BytesIO
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "transbridge"
PYTHON_VERSION = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
# Pin the executable archive *before* extracting or running any of its code.
# https://www.python.org/downloads/release/python-31411/
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def _read_archive(archive: Path | None) -> bytes:
    if archive is None and (local := os.environ.get("TRANSBRIDGE_WORKBENCH_PYTHON_ZIP")):
        archive = Path(local)
    if archive is not None:
        return archive.read_bytes()
    try:
        with urlopen(PYTHON_URL, timeout=60) as response:
            return response.read(32 * 1024 * 1024)
    except (HTTPException, OSError) as exc:
        raise RuntimeError(
            f"Cannot download {PYTHON_URL}. Retry or set TRANSBRIDGE_WORKBENCH_PYTHON_ZIP to the official archive."
        ) from exc


def _extract_python(archive: Path | None, destination: Path) -> None:
    data = _read_archive(archive)
    if hashlib.sha256(data).hexdigest() != PYTHON_SHA256:
        raise ValueError(f"Unexpected Python archive. Supply the official Windows x64 package from {PYTHON_URL}")
    with ZipFile(BytesIO(data)) as package:
        package.extractall(destination)
    # Keep import resolution within the managed runtime, including for -m.
    (destination / "python314._pth").write_text("python314.zip\n.\n", encoding="ascii")
    (destination / "runtime.txt").write_text(
        f"CPython {PYTHON_VERSION} (Windows x64 embeddable package)\n{PYTHON_URL}\n"
        "TransBridge restricts python314._pth to the embedded runtime and adds its standard-library-only SDK.\n",
        encoding="ascii",
    )


def _copy_sdk(destination: Path) -> str:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    metadata = destination / f"transbridge-{version}.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: transbridge\nVersion: {version}\n", encoding="utf-8"
    )
    sources = [PACKAGE / "__init__.py", PACKAGE / "_version.py", *(PACKAGE / "sdk").rglob("*.py")]
    for source in sources:
        target = destination / "transbridge" / source.relative_to(PACKAGE)
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)
    return version


def _verify_launcher(runtime: Path, version: str, workspace: Path) -> None:
    workspace.mkdir()
    (workspace / "transbridge.py").write_text("raise RuntimeError('SDK shadowed by workspace')", encoding="ascii")
    probe = workspace / "隔离检查.py"
    probe.write_text(
        "from pathlib import Path\n"
        "import sys, transbridge\n"
        "from transbridge import sdk\n"
        "from transbridge.sdk import _discovery, _pipe, _pipe_security\n"
        "root = Path(sys.executable).parent.resolve()\n"
        "assert sys.flags.isolated and sys.flags.no_site\n"
        "assert all(Path(p).resolve().is_relative_to(root) for p in sys.path)\n"
        "assert Path(sdk.__file__).resolve().is_relative_to(root)\n"
        "assert callable(sdk.connect) and 'PyQt6' not in sys.modules\n"
        f"assert transbridge.__version__ == {version!r}\n"
        f"assert sys.version.split()[0] == {PYTHON_VERSION!r}\n",
        encoding="utf-8",
    )
    subprocess.run(
        [runtime / "python.exe", "-I", "-B", "-m", "transbridge.sdk", "--launch", "a" * 32, probe],
        cwd=workspace,
        env={**os.environ, "PYTHONPATH": str(workspace)},
        check=True,
        timeout=30,
    )


def assemble(payload: Path, archive: Path | None = None) -> None:
    internal = payload.resolve() / "_internal"
    target = internal / "automation"
    if target.exists():
        raise FileExistsError(f"Expected clean PyInstaller output, found {target}")
    with TemporaryDirectory(dir=internal) as stage:
        runtime = Path(stage) / "automation"
        _extract_python(archive, runtime)
        version = _copy_sdk(runtime)
        _verify_launcher(runtime, version, Path(stage) / "测试 工作区")
        runtime.rename(target)


if __name__ == "__main__":
    assemble(Path(sys.argv[1]))
