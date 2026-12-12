# P1-2 历史主库配对译文的合成核查

2026-12-12 · [translation-memory / S15](../../../../plans/translation-memory/stories/story-15-main-library-storage-and-import.md)

新增 `scripts/check_synthetic_main_library_encoding.py`。脚本只在临时目录创建具名测试主库，直接构造历史误解码样例。先按来源和词条键配对，核对 CP932 日语原文，再对照 UTF-8 译文。只有译文与正确结果不同、又与按原文编码误读的结果相同时，才列为疑似乱码。

```powershell
uv run --offline --no-sync --no-cache python scripts/check_synthetic_main_library_encoding.py
uv run --offline --no-sync --no-cache ruff check --no-cache scripts/check_synthetic_main_library_encoding.py
uv run --offline --no-sync --no-cache ruff format --check --no-cache scripts/check_synthetic_main_library_encoding.py
```

五个合成样例均符合预期。仅 `Café` 误读为 `Cafﾃｩ` 的配对记录被标为疑似乱码。原文变化、人工改译、配对缺失和正常译文均单独识别。核查前后临时主库文件逐字节一致，临时目录已清理。Ruff 两项通过。

本次仅验证核查方法，未读写用户词典，无法据此判断真实历史主库是否受影响。配对导入的生产补丁未在此项中整合。
