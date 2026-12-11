# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""File filters are refreshed independently of the currently displayed strings page."""

from contextlib import closing

from transbridge.application.tasks import CancellationToken


def read_files_for_filter(api, project_id: int, cancel) -> list:
    with closing(api):
        data = api.list_files(project_id, cancellation=CancellationToken(cancel))
    return data if isinstance(data, list) else []


def file_filter_options(files: list, selected_id: int | None, selected_name: str) -> list[tuple[str, int | None]]:
    """Retain a directly selected file even if the latest list does not include it yet."""
    options = [("全部文件", None)]
    options.extend((item.get("name", str(item.get("id"))), item.get("id")) for item in files)
    if selected_id is not None and not any(file_id == selected_id for _, file_id in options):
        options.append((selected_name, selected_id))
    return options
