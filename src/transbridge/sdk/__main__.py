# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Run an explicitly named script in the external interpreter, never in the GUI."""

import argparse
from pathlib import Path
import re
import runpy
import sys

from transbridge import sdk


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -I -m transbridge.sdk", allow_abbrev=False)
    parser.add_argument("--launch", required=True, help="本次工作台连接标识")
    parser.add_argument("script", type=Path, help="要在此进程运行的 Python 文件")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{32}", args.launch):
        parser.error("请使用本次打开 Codex 时提供的完整启动命令。")
    if args.script.suffix.lower() != ".py" or not args.script.is_file():
        parser.error("请指定存在的 .py 脚本。")

    previous_id, argv = sdk._launch_id, sys.argv
    try:
        sdk._launch_id = args.launch
        sys.argv = [str(args.script), *args.arguments]
        runpy.run_path(str(args.script), run_name="__main__")
    finally:
        sdk._launch_id, sys.argv = previous_id, argv


if __name__ == "__main__":
    main()
