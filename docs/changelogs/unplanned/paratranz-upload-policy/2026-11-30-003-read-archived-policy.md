# 从 ParaTranz 归档原文直接读取上传规则

2026-11-30 · unplanned / paratranz-upload-policy · [FR3.8 项目上传政策](../../../requirements/paratranz-upload-policy.md)

打开上传窗口时，ParaTranz 项目中已有 `transbridge-policy.json`，但下载原文附件（`GET /projects/{projectId}/files/{fileId}/content?dl=1`）反复返回 HTTP 500，导致窗口停在规则读取阶段。同一账号读取同一文件的归档 JSON 成功，响应中的 `content` 包含完整规则原文。

## 文件变更

- 修改 [project_policy.py](../../../../src/transbridge/paratranz/project_policy.py) 的 `_source()`。找到规则文件后直接请求归档 JSON，检查 `content` 为字符串，移除开头可能存在的 BOM，再解析规则。空白原文和空数组仍按无规则处理。归档缺少有效原文时，错误消息包含规则文件名并中止本次流程。
- 修改 [test_project_upload_policy.py](../../../../tests/paratranz/test_project_upload_policy.py) 的 `MemoryProject.get_file_content()`，模拟归档响应。新增回归覆盖单次原文请求即可恢复受限规则、归档缺少有效内容，以及 HTTP 403 或 500 时中止且无写入。

## 验证

```powershell
uv run --offline --no-sync --no-cache pytest tests/paratranz/test_project_upload_policy.py tests/paratranz/test_upload_policy.py tests/paratranz/test_export_content_suggestions_api.py tests/ui/operations/test_upload_policy_flow.py -q
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\ruff.exe format --check src tests
git diff --check -- src/transbridge/paratranz/project_policy.py tests/paratranz/test_project_upload_policy.py
```

71 项定向测试通过，两项 Ruff 检查及 Git 差异空白检查通过。真实项目只读复测使用上传窗口的 `read_access(..., for_window=True)`，确认仅发出一次规则原文请求，无查询参数，返回 HTTP 200，解析出项目所有者身份及分类上传布局。

## 遗留项

ParaTranz 服务端附件下载返回 500 的内部原因待平台日志确认。本次在线验证覆盖读取已有规则，云端创建和替换规则仍仅有模拟测试证据。
