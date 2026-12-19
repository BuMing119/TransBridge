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
