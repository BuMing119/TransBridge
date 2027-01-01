# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Install an update after exit and reopen the application as the original user."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess
import sys

# The previous-run file is untrusted. Only a known outcome can supply UI text.
INSTALL_NOTICES = {
    "launch": "无法启动更新安装程序。请重新检查更新。",
    "timeout": "等待旧版退出超时，请关闭其他 TransBridge 窗口后再检查更新。",
    "missing": "安装包已移走，请重新检查更新。",
    "verification": "安装包校验失败，未执行安装。请重新检查更新。",
    "installer": "无法启动安装程序。请检查安装权限后再试。",
    "cancelled": "已取消安装。需要更新时可以重新检查更新。",
    "incomplete": "安装未完成。请查看安装日志，核对当前版本。",
    "reboot": "更新已安装，但需要重启 Windows 才能生效。请保存其他工作后手动重启电脑。",
    "application": "安装结束后未找到 TransBridge 程序。请查看安装日志。",
    "restart": "更新已安装，但无法重新打开 TransBridge。请手动启动软件。",
}


def launch_after_exit(installer: Path, *, sha256: str, previous_pid: int, application: Path | None = None) -> None:
    """Retain the caller's credentials; only Setup requests elevation."""

    script = _handoff_script(installer, sha256=sha256, previous_pid=previous_pid, application=application)
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded],
        close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=os.environ.get("LOCALAPPDATA") or str(Path.home()),
    )


def _handoff_script(installer: Path, *, sha256: str, previous_pid: int, application: Path | None = None) -> str:
    if len(sha256) != 64 or any(character not in "0123456789abcdefABCDEF" for character in sha256):
        raise ValueError("Invalid installer digest")
    if previous_pid <= 0:
        raise ValueError("Invalid application process ID")
    installer = installer.resolve()
    application = (application or Path(sys.executable)).resolve()
    log = installer.parent / "install.log"
    # Quote for Windows command-line parsing first, then for PowerShell literals.
    arguments = subprocess.list2cmdline([
        "/SP-",
        "/SILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/RESTARTEXITCODE=3010",
        "/NOCLOSEAPPLICATIONS",
        "/NORESTARTAPPLICATIONS",
        f"/DIR={application.parent}",
        f"/LOG={log}",
    ])

    def literal(value: object) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    notices = "; ".join(f"{literal(code)} = {literal(message)}" for code, message in INSTALL_NOTICES.items())
    return f"""
$ErrorActionPreference = 'Stop'
$installer = {literal(installer)}
$application = {literal(application)}
$errorFile = {literal(installer.parent / "last-update-error.txt")}
$logFile = {literal(log)}
$notices = @{{ {notices} }}
$outcome = 'timeout'
try {{
    for ($i = 0; $i -lt 240; $i++) {{
        if (-not (Get-Process -Id {previous_pid} -ErrorAction SilentlyContinue)) {{ break }}
        Start-Sleep -Milliseconds 500
    }}
    if (Get-Process -Id {previous_pid} -ErrorAction SilentlyContinue) {{ throw $outcome }}
    $outcome = 'missing'
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {{ throw $outcome }}
    $outcome = 'verification'
    if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne '{sha256.upper()}') {{
        throw $outcome
    }}
    # /SILENT skips the installer's postinstall launch. The original user helper
    # owns restart, so the application does not inherit Setup's elevated token.
    $outcome = 'installer'
    $setup = Start-Process -FilePath $installer -ArgumentList {literal(arguments)} -Verb RunAs -Wait -PassThru
    $outcome = 'incomplete'
    if ($setup.ExitCode -eq 3010) {{
        $outcome = 'reboot'
        throw $outcome
    }}
    if ($null -eq $setup.ExitCode -or $setup.ExitCode -ne 0) {{
        throw $outcome
    }}
    $outcome = 'application'
    if (-not (Test-Path -LiteralPath $application -PathType Leaf)) {{ throw $outcome }}
    $outcome = 'restart'
    if (Test-Path -LiteralPath $errorFile -PathType Leaf) {{ Remove-Item -LiteralPath $errorFile }}
    Start-Process -FilePath $application -WorkingDirectory {literal(application.parent)}
}} catch {{
    if ($outcome -eq 'installer' -and $_.Exception.GetBaseException().NativeErrorCode -eq 1223) {{
        $outcome = 'cancelled'
    }}
    $message = $notices[$outcome]
    if (Test-Path -LiteralPath $logFile -PathType Leaf) {{ $message += "`n`n安装日志：$logFile" }}
    try {{
        [System.IO.File]::WriteAllText($errorFile, $outcome, [System.Text.Encoding]::UTF8)
    }} catch {{
        $message += "`n无法保存错误记录。"
    }}
    Add-Type -AssemblyName PresentationFramework
    [void][System.Windows.MessageBox]::Show($message, 'TransBridge 更新未完成', 'OK', 'Error')
}}
"""
