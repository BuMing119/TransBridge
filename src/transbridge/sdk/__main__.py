# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Discover a workbench or run an explicitly bound script in the external interpreter."""

import argparse
import json
from pathlib import Path
import re
import runpy
import sys

from transbridge import sdk


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -I -m transbridge.sdk", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--launch", help="使用本次工作台连接标识运行脚本")
    mode.add_argument("--windows", action="store_true", help="仅列出本机工作台窗口")
    mode.add_argument("--auto", action="store_true", help="连接工作台窗口，必要时启动 TransBridge")
    parser.add_argument("--window", help="按窗口 ID 连接已有窗口")
    parser.add_argument("--project", help="按完整工程名匹配窗口")
    parser.add_argument("--variant", help="按完整翻译版本名匹配窗口")
    parser.add_argument("--source", help="按完整来源文件名匹配窗口")
    parser.add_argument("script", nargs="?", type=Path, help="要在此进程运行的 Python 文件")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    criteria = [name for name in (args.project, args.variant, args.source) if name is not None]
    if not args.auto and (args.window is not None or criteria):
        parser.error("--window、--project、--variant 和 --source 只能与 --auto 一起使用。")
    if args.auto or args.windows:
        if args.script is not None or args.arguments:
            parser.error("仅 --launch 模式可运行脚本。")
        if args.window is not None and not re.fullmatch("[0-9a-f]{32}", args.window):
            parser.error("窗口 ID 格式无效。")
        if args.window is not None and criteria:
            parser.error("--window 不能与工程、翻译版本或来源文件名一起使用。")
        if any(not name.strip() for name in criteria):
            parser.error("工程、翻译版本和来源文件名不能为空。")
        from ._auto import probe

        result = probe(
            list_only=args.windows,
            window_id=args.window,
            project=args.project,
            variant=args.variant,
            source=args.source,
        )
        print(json.dumps(result))
        if "error" in result:
            raise SystemExit(1)
        return
    if not re.fullmatch("[0-9a-f]{32}", args.launch):
        parser.error("连接标识格式无效。")
    if args.script is None or args.script.suffix.lower() != ".py" or not args.script.is_file():
        parser.error("--launch 缺少有效的 .py 脚本。")

    previous_id, argv = sdk._launch_id, sys.argv
    try:
        sdk._launch_id = args.launch
        sys.argv = [str(args.script), *args.arguments]
        runpy.run_path(str(args.script), run_name="__main__")
    except sdk.WorkbenchError as error:
        # A caller may already have written to stdout or committed changes. Never rerun its script.
        details = {"error": error.code, "message": error.message, "retryable": error.retryable}
        if error.request_id:
            details["request_id"] = error.request_id
        if error.operation_id:
            details["operation_id"] = error.operation_id
        print(json.dumps(details), file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        sdk._launch_id, sys.argv = previous_id, argv


if __name__ == "__main__":
    main()
