# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass, replace
import json
from typing import Any


@dataclass
class ToolResult:
    """工具执行结果。所有工具 SHALL 返回此类型。

    v2 变更:
    - success 从三态改为 bool + 独立 partial 字段 (B3)
    - 新增 get()/__getitem__ 字典兼容方法 (B2)
    """

    success: bool
    message: str
    data: Any = None
    failed_items: list[dict[str, Any]] | None = None
    truncated: bool = False
    partial: bool = False
    # C10: 错误分类字段
    error_category: str | None = None  # "network" | "auth" | "input" | "permission" | "config" | "internal"
    error_code: str | None = None  # e.g. "API_KEY_MISSING", "TIMEOUT"
    recovery_action: str | None = None  # 建议的恢复操作
    warnings: list[str] | None = None  # 非致命警告
    # FR7.17: 扩展字段
    pagination: dict[str, Any] | None = None  # {"page": 1, "total_pages": 5, "has_more": true, "total_count": 200}
    execution_meta: dict[str, Any] | None = None  # {"duration_ms": 850, "attempt": 2}
    tool_suggestions: list[str] | None = None  # ["get_visible_entries", "edit_translation"]

    def to_observation(self, tool_name: str, max_chars: int = 2000) -> str:
        """Return only the bounded display projection of the full observation."""
        return self.to_structured_observation(tool_name, max_chars).display_summary

    def to_structured_observation(self, tool_name: str, max_chars: int = 2000):
        """Keep the complete business result independent from display truncation."""
        from transbridge.application.security import project_business_data
        from transbridge.application.tools.contracts import StructuredObservation

        projected_fields = {
            field_name: project_business_data(getattr(self, field_name)) for field_name in self.__dataclass_fields__
        }
        projected = replace(self, **projected_fields)
        return StructuredObservation(
            tool_name=tool_name,
            result=projected._to_dict_unredacted(),
            display_summary=projected._to_observation_unredacted(tool_name, max_chars),
        )

    def _to_observation_unredacted(self, tool_name: str, max_chars: int) -> str:
        """序列化为 LLM 可解析的观察文本。

        格式:
          [OK] tool_name: 人读摘要
            data: {"key": "value", ...}
            pagination: {...}
            meta: {...}
            suggest: tool1, tool2
        """
        if self.partial:
            prefix = "[PARTIAL]"
        elif self.success:
            prefix = "[OK]"
        else:
            prefix = "[FAIL]"
        lines = [f"{prefix} {tool_name}: {self.message or ('完成' if self.success else '失败')}"]
        if self.data:
            data_budget = max(100, int(max_chars * 0.6))
            data_str = self._serialize_data(data_budget)
            if data_str:
                lines.append(f"  data: {data_str}")
        if self.warnings:
            lines.append(f"  warnings: {json.dumps(self.warnings, ensure_ascii=False)}")
        if self.pagination:
            lines.append(f"  pagination: {json.dumps(self.pagination, ensure_ascii=False, default=str)}")
        if self.execution_meta:
            lines.append(f"  meta: {json.dumps(self.execution_meta, ensure_ascii=False, default=str)}")
        if self.tool_suggestions:
            lines.append(f"  suggest: {', '.join(self.tool_suggestions)}")
        if self.failed_items:
            lines.append(f"  failed: {len(self.failed_items)} items")
            if len(self.failed_items) <= 3:
                lines.append(f"  failed_details: {json.dumps(self.failed_items, ensure_ascii=False, default=str)}")
        if self.truncated:
            lines.append("  truncated: true")
        result = "\n".join(lines)
        if len(result) > max_chars:
            keep = max_chars - 30
            cut = result.rfind("\n", 0, keep)
            if cut < max_chars // 2:
                cut = keep
            result = result[:cut] + "\n  ...(truncated)"
        return result

    def _serialize_data(self, max_chars: int) -> str:
        """智能序列化 data 字典。大数据自动摘要（列表→count+sample）。"""
        if not self.data:
            return ""
        try:
            full = json.dumps(self.data, ensure_ascii=False, default=str, separators=(",", ":"))
        except (TypeError, ValueError):
            full = json.dumps(self.data, ensure_ascii=False, default=str)
        if len(full) <= max_chars:
            return full
        # 非 dict 类型：直接截断
        if not isinstance(self.data, dict):
            return full[: max_chars - 3] + "..."
        # 大数据：智能摘要
        summary: dict[str, Any] = {}
        large_list_keys = {"entries", "projects", "tasks", "collections", "history", "details"}
        for list_key in large_list_keys:
            if list_key in self.data and isinstance(self.data[list_key], list):
                lst = self.data[list_key]
                summary[f"{list_key}_count"] = len(lst)
                if lst:
                    sample = []
                    for item in lst[:2]:
                        if isinstance(item, dict):
                            sample.append({
                                k: (str(v)[:80] if isinstance(v, str) and len(str(v)) > 80 else v)
                                for k, v in list(item.items())[:5]
                            })
                        else:
                            sample.append(str(item)[:120])
                    summary[f"{list_key}_sample"] = sample
                continue
        for k, v in self.data.items():
            if k in large_list_keys:
                continue
            if isinstance(v, (str, int, float, bool, type(None))):
                if isinstance(v, str) and len(v) > 100:
                    summary[k] = v[:100] + "..."
                else:
                    summary[k] = v
            elif isinstance(v, list):
                summary[f"{k}_count"] = len(v)
                if v and len(v) <= 3:
                    summary[k] = [str(x)[:80] for x in v]
            elif isinstance(v, dict):
                summary[f"{k}_keys"] = list(v.keys())[:10]
                summary[f"{k}_size"] = len(v)
            else:
                summary[k] = str(v)[:100]
        return json.dumps(summary, ensure_ascii=False, default=str, separators=(",", ":"))[:max_chars]

    def _to_dict_unredacted(self) -> dict[str, Any]:
        result: dict[str, Any] = {"success": self.success, "message": self.message}
        if self.partial:
            result["partial"] = True
        if self.data is not None:
            result["data"] = self.data
        if self.failed_items is not None:
            result["failed_items"] = self.failed_items
        if self.truncated:
            result["truncated"] = self.truncated
        if self.error_category:
            result["error_category"] = self.error_category
        if self.error_code:
            result["error_code"] = self.error_code
        if self.recovery_action:
            result["recovery_action"] = self.recovery_action
        if self.warnings:
            result["warnings"] = self.warnings
        if self.pagination:
            result["pagination"] = self.pagination
        if self.execution_meta:
            result["execution_meta"] = self.execution_meta
        if self.tool_suggestions:
            result["tool_suggestions"] = self.tool_suggestions
        return result

    def to_dict(self) -> dict[str, Any]:
        """Detach the complete business result and hide explicitly typed secrets."""
        from transbridge.application.security import project_business_data

        return project_business_data(self._to_dict_unredacted())

    # B2: 字典兼容方法
    def get(self, key: str, default: Any = None) -> Any:
        if key == "success":
            return self.success
        if key == "message":
            return self.message
        if key == "data":
            return self.data
        if key == "partial":
            return self.partial
        if key == "failed_items":
            return self.failed_items
        if key == "truncated":
            return self.truncated
        if key == "error_category":
            return self.error_category
        if key == "error_code":
            return self.error_code
        if key == "recovery_action":
            return self.recovery_action
        if key == "warnings":
            return self.warnings
        if key == "pagination":
            return self.pagination
        if key == "execution_meta":
            return self.execution_meta
        if key == "tool_suggestions":
            return self.tool_suggestions
        return default

    def __getitem__(self, key: str) -> Any:
        sentinel = object()
        value = self.get(key, sentinel)
        if value is sentinel:
            raise KeyError(key)
        return value

    @classmethod
    def ok(cls, message: str = "操作成功", data: dict | None = None, warnings: list[str] | None = None) -> ToolResult:
        return cls(success=True, message=message, data=data, warnings=warnings)

    @classmethod
    def fail(
        cls,
        message: str,
        failed_items: list | None = None,
        *,
        data: Any = None,
        error_category: str | None = None,
        error_code: str | None = None,
        recovery_action: str | None = None,
    ) -> ToolResult:
        return cls(
            success=False,
            message=message,
            data=data,
            failed_items=failed_items,
            error_category=error_category,
            error_code=error_code,
            recovery_action=recovery_action,
        )

    @classmethod
    def partial_ok(cls, message: str, data: dict | None = None, failed_items: list | None = None) -> ToolResult:
        """部分成功 —— success=True, partial=True (B3 变更)"""
        return cls(success=True, partial=True, message=message, data=data, failed_items=failed_items)
