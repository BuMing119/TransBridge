# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Start a source-aware task without blocking the configuration window."""

from PyQt6.QtWidgets import QMessageBox


def register_launch(window):
    """The owner that installs the launch also releases that exact attempt."""
    from .task_launch import TaskLaunch

    launch = TaskLaunch(window)
    window.run_controller.register_launch(launch)
    return launch


def start_task(window) -> None:
    if window.run_controller.pending_launch is not None or window.run_controller.is_running:
        QMessageBox.warning(window, "AI 翻译", "已有任务正在启动。")
        return
    launch = register_launch(window)
    timer = getattr(window, "_task_refresh_timer", None)
    if timer is not None:
        timer.stop()
    refresh = getattr(window, "request_task_refresh", None)
    if refresh is not None:
        refresh()
    launch.start()
