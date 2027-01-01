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
- **FOMOD Translation** — Compare installers, reuse translations for plugins and installer text, review changes, and rebuild the archive.

## Using Codex and Python with the Windows workbench

Open a local project and go to **智能助手**. Click **在 Codex 中打开** (Open in Codex) to the left of the model name in the upper-right corner. This opens the project's Codex workspace. The scripting guide is in English. The prefilled message uses the TransBridge interface language. Add your instructions and send it when ready. You can start without selecting entries or configuring a built-in model.

**You can reuse the connection command for as long as you keep the same project, translation version and file open in the same TransBridge window.** You can minimize the window. Closing the project or window, or switching projects, versions or files, invalidates the command. Clicking **在 Codex 中打开** again replaces the previous command.

The Codex project and workspace folder use the name `TransBridge-<project name>`, for example `Documents\TransBridge\Codex\TransBridge-Beyond Skyrim`. If that name is taken, TransBridge adds a number such as `TransBridge-Beyond Skyrim (2)`. The project name in TransBridge stays “Beyond Skyrim”.

TransBridge adds the prefix to existing registered workspaces in Documents and keeps their scripts and reference files. If the only previous workspace is in AppData, TransBridge copies its contents into the new folder and leaves the original intact. Codex may ask you to trust the new folder. If OneDrive syncs Documents, it may also sync your scripts and reference files.

Codex can read all entries in the current file, look up terminology and related dialogue, control the workbench, edit translations and undo edits. Try “Show me the before and after for these three lines. Leave the translations unchanged” or “Replace ‘old name’ with ‘new name’ in the selected translations.” The workbench cannot verify your conversation with Codex. When a [script](src/transbridge/resources/codex/API.md) edits or undoes a translation, the change takes effect immediately.

If Codex fails to open, follow the instructions to open the folder and run the connection command manually. Scripts retain their host permissions and may share queried text with an external model.

## Updating translations with the assistant or Codex

In either chat, specify the files and where to stop. Try “Compare the new original, the previous original and the previous translation. Show only the entries that need review.” You can then supply translations, keep the original text or retry failed entries before building a local ZIP or 7z. Analysis alone skips the translation model. Configure a translation model in TransBridge to translate missing entries automatically.

After connecting your Nexus Mods account, try “Check for updates to this project's original files. Don't download anything yet.” You can then choose a version to download and review how replacing the source files would affect each translation version. The migration preview saves the current project first. Once the source files have been updated and the project has reloaded, reopen Codex from the workbench to reconnect.

To prepare a release, try “Preview the update using the archive we just built. Show the account, target page, file, version and warnings.” A preview uploads nothing. The assistant or Codex should submit only after you explicitly confirm that preview in chat. If the outcome is unclear, check the release history before retrying.

Online Nexus access is currently limited to source builds and designated test builds. Live account verification and public distribution are pending. See [Nexus Mods support (Chinese)](https://github.com/BuMing119/TransBridge/blob/dev/docs/requirements/nexus-mods-integration.md).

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
