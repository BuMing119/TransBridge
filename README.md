# TransBridge

**简体中文** | [English](README_EN.md)

面向 Bethesda 游戏 Mod 本地化的一站式翻译工作台。

TransBridge 整合了插件解析、译文迁移、翻译编辑、术语管理与 AI 辅助翻译等功能，支持与 xTranslator、ESP-ESM Translator 和 ParaTranz 配合使用。

[下载最新版本](https://github.com/BuMing119/TransBridge/releases) · [反馈问题](https://github.com/BuMing119/TransBridge/issues) · [更新日志](https://github.com/BuMing119/TransBridge/blob/dev/docs/更新日志.md)

> [!IMPORTANT]
> 目前仅支持《上古卷轴 V：天际》（The Elder Scrolls V: Skyrim）。

> [!WARNING]
> 项目仍处于早期开发阶段，功能与数据结构可能发生变化。建议在使用前备份重要文件。

## 功能特性

- **翻译工作台** — 管理本地翻译工程，编辑、检索与导出译文。
- **译文迁移** — 从已有翻译文件中提取并匹配译文，复用历史翻译成果。
- **术语管理** — 构建项目术语库，统一译名与翻译风格。
- **AI 辅助翻译** — 支持批量翻译、校对与智能助手。
- **ParaTranz 集成** — 在本地工作台中管理与同步远程翻译项目。
- **FOMOD 翻译** — 支持 Mod 安装向导的本地化。

## Windows 开发版的工作台 Python API

在仓库的 uv 环境中用 PowerShell 启动，先用合成工程试用。入口默认关闭，安装版尚未开放。

~~~powershell
$env:TRANSBRIDGE_WORKBENCH_API = "1"
uv run --frozen transbridge gui
~~~

打开本地工程、选中词条，进入「智能助手 → 在 Codex 中打开」。默认只共享启动时的选区。核对工程、版本和来源，再决定是否允许查询关联资料或操作视图。可以使用对话框中的命令手动运行[示例脚本](src/transbridge/resources/codex/API.md)。Windows 上已验证独立 Python 进程连接，Codex 桌面端的工作区信任和客户端审批仍待实机验收。

启动前设置 `TRANSBRIDGE_CODEX=0` 可只生成手动命令。另设 `TRANSBRIDGE_WORKBENCH_EDITS=1` 可启用送审选项和操作历史。每批修改仍需在原窗口勾选确认。脚本拥有宿主授予的其他权限，查询内容可能交给外部模型。用「断开并撤权」结束本次共享。

## 支持的格式

| 类型 | 文件格式 |
| --- | --- |
| Bethesda 插件 | `.esp` `.esm` `.esl` |
| xTranslator | `.xml` `.sst` |
| ESP-ESM Translator | `.xml` `.eet` |
| ParaTranz | `.json` |
| Dynamic String Distributor | `.json` |
| Skyrim Strings | `.strings` `.dlstrings` `.ilstrings` |
| FOMOD | `ModuleConfig.xml` |

部分格式仍处于实验性支持阶段，各格式的导入与导出能力有所不同。

## 开源许可

TransBridge 基于 [GNU GPL v3](LICENSE) 开源。

历史贡献者、署名要求及第三方组件许可详见 [NOTICE](NOTICE)。
