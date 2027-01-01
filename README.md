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
- **FOMOD 翻译** — 对比新旧安装包，复用插件和安装界面的旧译，审校后生成汉化包。

## 在 Windows 工作台使用 Codex 和 Python

打开本地工程，进入「智能助手」，点击右上角模型名称左侧的 **「在 Codex 中打开」**，即可打开当前工程的 Codex 工作区。无需先选中词条或配置内置模型。工作区里的脚本指南使用英文。预填消息跟随 TransBridge 的界面语言，你可以补充要求后再发送。

**只要在同一个 TransBridge 窗口保持当前工程、翻译版本和文件打开，就能一直复用这条连接命令。** 窗口可以最小化。关闭工程或窗口、切换工程、版本或文件后，原命令失效。再次点击「在 Codex 中打开」会用新命令替换旧命令。

Codex 项目和工作区文件夹使用 `TransBridge-项目名`，例如 `文档\TransBridge\Codex\TransBridge-超越天际`。重名时追加序号，如 `TransBridge-超越天际 (2)`。TransBridge 内的工程名仍是「超越天际」。

TransBridge 会为“文档”中已登记的旧工作区补上前缀，保留脚本和资料。若只有 AppData 中的旧工作区，首次创建新目录时会复制其内容并保留原件。Codex 可能询问是否信任新目录。如果“文档”已启用 OneDrive 同步，工作区里的脚本和资料也可能随之同步。

Codex 能查看当前文件的全部词条、术语和相关对话，操作工作台，也能直接修改或撤销译文。想先看效果，可以说“列出这三句的润色前后对照，先别改”。想直接修改，可以说“把选中译文里的‘旧称’都改成‘新称’”。工作台无法核实你和 Codex 的对话。[脚本](src/transbridge/resources/codex/API.md)调用修改或撤销接口时，改动立即生效。

若无法唤起 Codex，可按提示手动打开目录并运行连接命令。脚本保留宿主授予的权限，查询内容可能交给外部模型。

## 让智能助手或 Codex 更新汉化

在任一对话里说明要处理的文件和希望停在哪一步。例如可以说“对比新版原包、旧版原包和旧汉化包，只列出需要复核的译文”。接着可以指定译文、保留原文或重试失败项，再生成本地 ZIP 或 7z。只分析时不会调用翻译模型，使用自动补译时需要先配置 TransBridge 的翻译模型。

连接 Nexus Mods 账号后，可以说“检查当前工程的原版有没有更新，先别下载”。也可以指定版本下载，预览迁移对各翻译版本的影响，再决定是否更新工程来源。预览迁移会先保存当前工程。更新来源并刷新工程后，需从工作台重新打开 Codex。

要发布时，可以说“用刚生成的汉化包预览更新，列出账号、目标页面、文件、版本和警告”。预览不会上传。在对话中明确确认本次预览后，助手或 Codex 才应提交。结果不明时先查发布记录，避免重复上传。

Nexus 联网目前仅供源码和指定测试构建使用，真实账号读写与公开发行仍待验证。详见 [Nexus Mods 支持范围](https://github.com/BuMing119/TransBridge/blob/dev/docs/requirements/nexus-mods-integration.md)。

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
