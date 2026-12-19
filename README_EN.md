# TransBridge

[简体中文](README.md) | **English**

An all-in-one localization workbench for Bethesda game mods.

TransBridge brings together plugin parsing, translation migration, editing, terminology management, and AI-assisted translation, with support for xTranslator, ESP-ESM Translator, and ParaTranz.

[Download](https://github.com/BuMing119/TransBridge/releases) · [Report an Issue](https://github.com/BuMing119/TransBridge/issues) · [Changelog (Chinese)](https://github.com/BuMing119/TransBridge/blob/dev/docs/更新日志.md)

> [!IMPORTANT]
> Currently, only **The Elder Scrolls V: Skyrim** is supported.

> [!NOTE]
> English localization of the application is currently in development. The user interface is primarily available in Simplified Chinese.

> [!WARNING]
> TransBridge is in early development. Features and data structures may change. Please back up your important files before use.

## Features

- **Translation Workbench** — Manage local projects, edit translations, search entries, and export files.
- **Translation Migration** — Match and reuse translations from existing files.
- **Terminology Management** — Build project-specific glossaries and maintain consistent terminology.
- **AI-Assisted Translation** — Batch translation, proofreading, and an integrated AI assistant.
- **ParaTranz Integration** — Manage and synchronize remote translation projects.
- **FOMOD Translation** — Localize mod installation wizards.

## Supported Formats

| Type | File Formats |
| --- | --- |
| Bethesda Plugins | `.esp` `.esm` `.esl` |
| xTranslator | `.xml` `.sst` |
| ESP-ESM Translator | `.xml` `.eet` |
| ParaTranz | `.json` |
| Dynamic String Distributor | `.json` |
| Skyrim Strings | `.strings` `.dlstrings` `.ilstrings` |
| FOMOD | `ModuleConfig.xml` |

Support for some formats is experimental. Import and export capabilities vary by format.

## License

TransBridge is distributed under the [GNU General Public License v3.0](LICENSE).

See [NOTICE](NOTICE) for historical contributors, attribution requirements, and third-party licenses.
