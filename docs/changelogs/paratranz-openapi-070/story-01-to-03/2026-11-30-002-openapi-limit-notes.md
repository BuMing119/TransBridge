# ParaTranz API 调用限制与权限注释

2026-11-30 · paratranz-openapi-070 / Story 01、02 · [接口与导出计划](../../../../plans/paratranz-openapi-070/plan.md) · [官方 OpenAPI 0.7.1](https://paratranz.cn/api-docs?format=json)

## 源码注释

- `file_publication.py` 在文件网关说明每用户每分钟 480 次的额度跨设备共享，并记录进程内默认 0.5 秒间隔和最多 5 个在途请求。`artifact_file_reads.py` 在 50 文件阈值旁说明切换至新项目 ZIP 所需的管理员权限。
- `paratranz_strings_api.py` 指明批量编辑每批 1～1000 条、文件锁返回 423、分页范围及长原文的术语匹配结果。`ui/paratranz/strings_tab.py` 在批量改状态入口标注当前选择范围与跨页扩展时的分批要求。
- `paratranz_files_api.py` 标明上传、更新和导入所需角色，限定 1 MiB 约束适用于序列化后的文件扩展信息，并说明文件列表的 size 语义。
- `paratranz_project_api.py` 补充项目搜索长度、分页范围及标签规则限制。`paratranz_tasks_api.py` 标明分页范围以及任务词条关联请求由调用方负责分批。
- `paratranz_terms_api.py` 说明重复术语、术语总量超限与角色权限可能产生相同的 403。`paratranz_suggestions_api.py` 澄清匹配率参数的服务端校验范围，以及机翻串行调用与缓存刷新规则。

## 验证

94 项相关离线用例通过。全仓 Ruff 静态检查与格式检查通过。对照本次修改前后的 9 个 Python 文件，移除文档字符串后的语法树逐文件一致。

```powershell
uv run --offline --no-sync --no-cache pytest tests/paratranz/test_openapi_070_contract.py tests/paratranz/test_file_upload_sorted_keys.py tests/paratranz/test_export_content_suggestions_api.py tests/ui/test_paratranz_query_context.py -q --tb=short
uv run --offline --no-sync --no-cache ruff check --no-cache src tests
uv run --offline --no-sync --no-cache ruff format --no-cache --check src tests
git diff --check
```

## 验证范围

本次仅标注现有调用契约。普通成员达到本地 ZIP 阈值后的线上行为仍待真实账号验证。
