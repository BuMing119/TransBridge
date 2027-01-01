# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Plain-language details for the existing assistant confirmation card."""

from transbridge.application.mod_tasks.types import TaskError


def _previous(context, args, expected):
    task = context.app_context.mod_tasks.assistant(context, "tasks.status", {"id": args["preview_task_id"]})
    if task["action"] != expected or task["status"] != "completed":
        raise TaskError("PREVIEW_REQUIRED", "请先完成对应的预览。")
    return task["result"]


def _release(context, args):
    preview = _previous(context, args, "nexus.preview_release")
    if not preview.get("ready"):
        raise TaskError("PREVIEW_REQUIRED", "请重新核对发布记录。")
    meta = preview["metadata"]
    target = f"更新文件 {preview['file']}（{preview['file_id']}）" if preview.get("file_id") else "添加新文件"
    if preview.get("previous_version"):
        target += f"，原版本 {preview['previous_version']}"
    summary = [
        f"将以 {preview['account']} 在 {preview['page']}（页面 {preview['page_id']}）公开发布。",
        f"{target}，上传 {preview['archive']['filename']}，名称 {meta['name']}，版本 {meta['version']}。",
        *preview.get("side_effects", ()),
        *preview.get("warnings", ()),
        "撤销本轮无法撤回公开发布。",
    ]
    details = []
    for label, text in (
        ("文件说明", meta.get("description")),
        ("追加更新日志", meta.get("changelog")),
        ("原简介", preview.get("previous_summary")),
        ("替换后的简介", meta.get("summary")),
        ("页面正文改动", preview.get("description_diff")),
        ("替换后的正文", meta.get("page_description")),
    ):
        if text is not None:
            details.append(f"{label}\n{text or '（空）'}")
    return "\n".join(summary), "\n\n".join(details)


def _migration(context, args):
    preview = _previous(context, args, "nexus.preview_migration")
    if preview.get("status") != "ready":
        raise TaskError("PREVIEW_REQUIRED", "请先完成源文件配对。")
    version = preview.get("version") or "本地文件"
    return [
        f"先备份工程，再用 {version} 更新全部 {preview['variant_count']} 个翻译版本。",
        "此次更新不会自动补译或上传。",
    ]


def task_notice(spec, args, context) -> tuple[str, str]:
    if spec.name == "nexus_publish":
        return _release(context, args)
    if spec.name == "nexus_migrate":
        return "\n".join(_migration(context, args)), ""
    lines = []
    details = []
    for fields, label in ((spec.input_paths, "读取"), (spec.output_paths, "保存到")):
        for field in fields:
            if field in args:
                paths = args[field] if isinstance(args[field], list) else [args[field]]
                if len(paths) > 5:
                    lines.append(f"{label} {len(paths)} 个文件，请核对下方完整路径。")
                    details.extend(f"{label} {path}" for path in paths)
                else:
                    lines.extend(f"{label} {path}" for path in paths)
    if args.get("overwrite") or args.get("overwrite_confirmed"):
        lines.append("允许替换已有的同名汉化包。")
    if spec.name in {"fomod_translate", "fomod_resume"} and args.get("ai_enabled", True):
        lines.append("需要补译时会使用已配置的翻译模型。")
    if spec.name == "nexus_preview_migration":
        lines.append("保存当前工程并检查原版更新，暂不替换源文件。")
    if "page_id" in args:
        lines.append(f"Nexus Mods 页面 {args['page_id']}")
    if "file_id" in args:
        lines.append(f"文件编号 {args['file_id']}")
    if "version_id" in args:
        lines.append(f"版本编号 {args['version_id']}")
    return "\n".join(lines) or spec.display_name, "\n".join(details)
