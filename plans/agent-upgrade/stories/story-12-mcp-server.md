# Story 12: MCP Server

**所属方案**: `plans/agent-upgrade/plan.md`
**技术模块**: smart_assistant/mcp
**状态**: 已确认
**创建日期**: 2026-05-10

## 前置依赖

### 上游 Story
- Story-06（同 plan）：必须已完成 → ToolRegistry namespace 扩展就绪
- Story-08（同 plan）：必须已完成 → ToolSpec.permission 字段就绪（MCP 安全约束依赖权限分级）

### 引用的架构决策
- [ADR-012](../../../docs/adr/012-safety-observability-mcp.md) 规定 MCP 的入口许可和通道策略。
- [ADR-057](../../../docs/adr/057-assistant-agent-delegation.md) 将主代理委派、子代理专用查询、结果回查和结束控制限定在助手内部。

## 验收标准

- [ ] `MCPServer` 类：`run_stdio()` 从 stdin 读取 JSON-RPC 请求，处理后写入 stdout
- [ ] `MCPAdapter` 类：ToolSpec → MCP Tool 定义 JSON Schema 转换
- [ ] `tools/list` 仅返回当前可用、获准向 MCP 公开且符合通道策略的工具。
- [ ] `tools/call` 按名称再次检查相同的入口许可、可用性和通道策略，核准后经共用护栏执行。
- [ ] admin 级工具默认不暴露。管理白名单不能扩大入口许可，也不能替代必要确认。
- [ ] 分别验证正式入口和兼容适配器。内部能力即使标为 `read`、列入管理白名单或被猜出名称，仍须在列表中不可见、按名调用被拒且执行次数为零。已公开工具在列出后撤权也须拒绝调用。
- [ ] write 级工具 MCP 通道中可配置策略（allow/deny，默认 deny）
- [ ] `[mcp]` INI section：enabled/transport/admin_tool_whitelist/write_tool_policy
- [ ] MCP Server 启用时在应用启动日志中输出监听信息

## 数据流

```
外部 MCP Client (子进程)
  │
  │ stdio: stdin → JSON-RPC request
  ▼
MCPServer.run_stdio()
  │
  ├─→ 解析 JSON-RPC: {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
  │
  ├─→ 路由:
  │     "tools/list" → MCPAdapter.list_tools()
  │       ├─ 正式入口使用其公开能力清单，兼容适配器从 ToolRegistry 取候选
  │       ├─ 依据入口许可、当前可用性和通道策略筛选
  │       └─ 转换为 MCP Tool 格式 → JSON Schema
  │
  │     "tools/call" → MCPAdapter.call_tool(name, arguments)
  │       ├─ 在当前入口按名解析，重新应用 tools/list 的筛选规则
  │       ├─ 正式入口调用对应应用操作，兼容工具通过 execute_with_guardrails 执行
  │       └─ 包装为 MCP CallToolResult 格式
  │
  └─→ stdout: JSON-RPC response
```

## 关键接口

### server.py（新建）

```python
import sys
import json

class MCPServer:
    """MCP stdio JSON-RPC Server。在独立线程中运行，不阻塞主线程。"""

    def __init__(self, registry: ToolRegistry, adapter: MCPAdapter, ctx):
        self._registry = registry
        self._adapter = adapter
        self._ctx = ctx
        self._running = False

    def run_stdio(self):
        """从 stdin 逐行读取 JSON-RPC 请求，处理后写入 stdout。"""
        self._running = True
        for line in sys.stdin:
            if not self._running:
                break
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
                response = self._handle_request(request)
                sys.stdout.write(json.dumps(response) + "\n")
                sys.stdout.flush()
            except json.JSONDecodeError:
                sys.stdout.write(json.dumps({
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700, "message": "Parse error"}
                }) + "\n")
                sys.stdout.flush()

    def _handle_request(self, request: dict) -> dict:
        method = request.get("method", "")
        req_id = request.get("id")
        if method == "tools/list":
            return self._list_tools(req_id)
        elif method == "tools/call":
            return self._call_tool(request.get("params", {}), req_id)
        else:
            return {"jsonrpc": "2.0", "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def stop(self):
        self._running = False
```

### adapter.py

[MCPAdapter](../../../src/transbridge/smart_assistant/mcp/adapter.py) 的正式入口按公开能力清单处理 `list_tools()` 和 `call_tool(name, arguments)`，未知名称不能回退至兼容注册表。兼容适配器在枚举和调用时共用入口判定。ToolSpec 仅提供候选定义与参数 Schema，命名空间和权限等级都不授予 MCP 访问权。

## 实现步骤

### 步骤 1: MCPAdapter

**涉及文件**: `src/transbridge/smart_assistant/mcp/adapter.py`（新建）

**实现要点**:
- ToolSpec → MCP Tool JSON Schema 转换
- 先检查入口许可和工具可用性，再执行通道策略。需要确认且无法取得确认时拒绝调用。
- 兼容适配器将共用护栏的执行结果包装为 MCP CallToolResult。

**边界条件**:
- ToolSpec.parameters 为空 → inputSchema.properties 为空对象
- 工具执行抛异常 → 返回 isError: true，含异常信息

### 步骤 2: MCPServer

**涉及文件**: `src/transbridge/smart_assistant/mcp/server.py`（新建）

**实现要点**:
- stdio JSON-RPC 2.0 协议
- 方法路由：tools/list / tools/call
- 错误处理：JSON 解析错误 → -32700、方法不存在 → -32601
- stop() 方法：设置 _running=False 优雅退出
- 职责边界：Server 只做协议层，不关心工具注册/权限（由 Adapter 负责）

**边界条件**:
- stdin 空行 → 跳过
- JSON 解析失败 → 返回 Parse error（不崩溃）
- 多个请求并发 → 串行处理（stdio 天然串行）

### 步骤 3: mcp/__init__.py

**涉及文件**: `src/transbridge/smart_assistant/mcp/__init__.py`（新建）

### 步骤 4: INI 配置 + 启动集成

**涉及文件**: `src/transbridge/paratranz/config_manager.py`（修改）、应用启动入口（修改）

**实现要点**:
- `[mcp]` INI section:
  ```ini
  [mcp]
  enabled = false
  transport = stdio
  admin_tool_whitelist =
  write_tool_policy = deny
  ```
- 启动入口：读取 [mcp] section → enabled=true → 创建 MCPServer 实例 → 在独立线程中调用 run_stdio()
- 启动日志输出："MCP Server 已启动 (stdio)"

**边界条件**:
- [mcp] section 不存在 → 全部使用默认值（enabled=false）
- admin_tool_whitelist 为空字符串 → 不暴露任何 admin 工具

## 文件变更清单

| 文件 | 操作 | 说明 |
|------|------|------|
| `smart_assistant/mcp/__init__.py` | 新建 | 子包入口 |
| `smart_assistant/mcp/server.py` | 新建 | MCPServer（stdio JSON-RPC） |
| `smart_assistant/mcp/adapter.py` | 新建 | MCPAdapter（ToolSpec 映射 + 安全过滤） |
| `paratranz/config_manager.py` | 修改 | [mcp] INI section 支持 |
| 应用启动入口 | 修改 | MCP Server 启动集成 |

## 风险与注意事项

- **风险**: MCPServer 运行在独立线程中占用 stdin/stdout，可能与 PyInstaller 打包后的标准 I/O 冲突 → 缓解：MCP 默认 disabled，用户显式启用
- MCP 通道没有 UI 确认机制。write 工具默认拒绝，即使配置为允许也须满足入口许可和确认要求。
- **注意**: MCPServer 的 ctx 在创建时绑定，整个生命周期不变。如需切换项目，需重启 MCP Server
- **注意**: JSON-RPC 的 id 字段由 Client 提供，Server 原样返回——不生成新的 id
