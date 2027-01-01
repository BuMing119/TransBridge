# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""User-facing description alongside the local log groups."""

from pathlib import Path

from .protection import check_directory

GUIDE = """TransBridge 本地日志

日志可能包含翻译内容、对话记录和本地文件路径。分享前请确认其中没有不希望公开的信息。
打开此文件夹不会发送日志。日志仅保存在本机，不会自动上传，也不随工程包分发。

按操作查找
application    每次启动后的运行记录
assistant      按账户、会话和每次请求分组的助手对话、模型调用及子任务
translation    AI 翻译、校对和润色，可继续用 AI 日志查看器查阅
paratranz      同步、比较和上传下载记录
project        工程打开、导入、保存、备份和恢复记录
export         导出、写回和发布结果

文件夹名包含本地日期、时间、插件或工程短名（如有）、操作及识别码。
summary.log 记录本组结果及是否完整，events.jsonl 记录操作明细。
应用运行记录和 AI 各通道还可使用独立的 .log 文件。意外退出或磁盘空间不足可能导致记录不完整。

保留和删除
已结束的日志通常保留 14 天，合计超过 5 GiB 时先清理较早结束的记录。
正在使用的记录和最近一次完整任务受到保护，实际占用可能超过上限。
清空对话不会立即删除日志。删除会话后会清理该会话专属明细，文件被占用时稍后重试。
旧版日志保留在原位置，不参加上述自动清理。
"""


def ensure_guide(root: Path) -> None:
    root.mkdir(exist_ok=True, parents=True)
    check_directory(root, root)
    path = root / "日志说明.txt"
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(GUIDE)
    except FileExistsError:
        # A previous guide or a user-owned entry has priority over this copy.
        return
