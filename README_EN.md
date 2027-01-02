# TransBridge

[简体中文](README.md) | **English**

An all-in-one localization workbench for Bethesda game mods.

TransBridge manages localization from parsing plugins and migrating translations through terminology management, batch translation, review, and writing files. It works with xTranslator, ESP-ESM Translator, and ParaTranz.

[Download](https://github.com/BuMing119/TransBridge/releases) · [Report an Issue](https://github.com/BuMing119/TransBridge/issues) · [Changelog (Chinese)](docs/更新日志.md)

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
- **AI-Assisted Translation** — Translate, polish and proofread in batches. Operate the workbench through Codex.
- **ParaTranz Integration** — Manage and synchronize remote translation projects.
- **FOMOD Translation** — Compare installers, reuse translations for plugins and installer text, review changes, and rebuild the archive.

## Upgrading from the built-in assistant

The built-in chat window, its model presets and the `Ctrl+Shift+I` shortcut have been removed. To work through a conversation, click **Open in Codex** on the Windows start page or in the workbench, or select Codex under **View → External Agents**. Desktop **AI Translation** uses the configured API. Codex can request a translation task through the workbench SDK.

Upgrading preserves local projects, saved task results, credentials, old conversations and logs. You cannot reopen old assistant sessions in this version. Pending requests stay inactive, and new sessions do not inherit permission to run or undo operations from those sessions.

## Using Codex for workbench commands or translation

| Goal | Where to start | What happens |
|---|---|---|
| Look up entries, edit translations, or start a task from chat | **Open in Codex** | Codex operates the current window through the workbench SDK. Batch tasks keep their selected provider. |
| Use your ChatGPT allowance for batch translation | Ask Codex to use local Codex for this task | Codex starts a workbench task. TransBridge sends each batch to the local Codex App Server. |

### Start translation from Codex

1. Sign in to Codex with ChatGPT on this computer and click **Open in Codex** in the workbench.
2. Try “Use local Codex for this task. Preview all untranslated dialogue, then start a TB translation job.” The [workbench SDK](src/transbridge/resources/codex/API.md) accepts `agent="codex"` on both preview and start. Omit it to use the saved API. Opening a chat leaves the API settings unchanged.

**New desktop jobs use the configured API.** Settings store only OpenAI-compatible or Anthropic services. Upgrading retires the previous default Codex model. Standalone terminology and FOMOD jobs use the API. Embedding settings are independent.

Codex chooses the model and reasoning level. No translation API key is required for a Codex task. TransBridge handles batching, terminology, validation, retries and review. Each request uses a fresh temporary thread without tools, chat history or the previous batch. Each task allows up to two concurrent calls. Job history and logs remain available. New jobs do not inherit this choice.

In **LLM 运行日志** (LLM run logs), select the translation or terminology call and scroll to the bottom to follow the response. Scroll up to pause. The task summary continues to show progress. If the model does not identify the final answer, the log waits for a successful response. An explicit output limit still allows a live preview. TransBridge checks the full response locally before passing it on for translation processing.

TransBridge tries the CLI bundled with Codex desktop first. It tries a standalone CLI only if the bundled one is missing, fails to start or has an incompatible protocol. If startup fails, update Codex and check your ChatGPT sign-in. Isolation, model, authentication and usage errors never switch the workflow to a paid API.

### Connect an external agent to the Windows workbench

Click **Open in Codex** (在 Codex 中打开) beside **打开已有工程…** on the start page or **AI 翻译** in the workbench. You can also choose **View → External Agents** (视图 → 外部 Agent…) and click Codex. Both open a new chat for the current window. You can start without opening a project, selecting entries or configuring a model.

Only Codex is available. Grey icons with a lock indicate agents that are not yet supported. Selecting an agent leaves your translation provider unchanged.

**After setup, start a new chat in the TransBridge 工作台 project in Codex and describe the task.** Codex finds or starts TransBridge and matches the project, translation version and file named in the chat. TransBridge handles brief loading, filtering and saving delays. If more than one target still fits, Codex asks which one you mean.

You can still click **Open in Codex** in a specific window to start a new chat. The prefilled message uses your TransBridge interface language and includes the connection command and any project, translation version and file open at launch. Check the details, add your instructions and send the message. Codex uses this command first. If Codex fails to open, check that the desktop client is installed and try again.

Ask Codex to create an empty project and import its first source, or find and open an existing project by name. You can list, create, copy or switch translation versions. Switching never discards unsaved edits. If a save is required, you decide whether to save.

Try “Apply the dictionary first. Use my current settings to translate the remaining untranslated dialogue in this project. Run strict proofreading and select the entries that need my attention.” Codex uses the [Python SDK](src/transbridge/resources/codex/API.md) to start TransBridge batch tasks with your configured provider. You can also look up terms and related dialogue, manage labels, import and write files or preview ParaTranz sync changes. For a preview, try “Show me the before and after for these three lines. Leave the translations unchanged.” The workbench cannot verify your conversation. Scripted edits and undo operations take effect immediately.

You can also ask Codex to pause all translation jobs from this launch or list recently exported Excel quality reports. Merging preserves manual edits by default. Review conflicts before explicitly choosing to replace them with saved results. Changing the saved API provider, address and model affects future API requests. Confirm credential reuse separately before switching services. Never paste keys into chat.

**Each connection belongs to one TransBridge window.** Established sessions have no fixed expiry. The window can stay minimized. Chats connected to one window share its view and keep separate tasks and undo records. Clicking **Open in Codex** again replaces only the previous command from that button. Closing the window revokes all its sessions. After a restart Codex finds the window again and checks prior results before continuing. It never automatically repeats a change with an uncertain outcome.

After setup, local programs running as the same Windows user with access to the SDK can also request a connection. TransBridge releases and restores idle connection resources as needed.

Stay in the same chat after switching projects, versions or files, or closing a project. Codex checks the new target and selection. Switching projects or versions or manually changing files invalidates old row references, tasks, previews and undo permissions, even if you switch back. When Codex switches files within one version, it can still inspect that version's task results and verify their source before merging.

The workspace lives in `Documents\TransBridge\Codex\TransBridge 工作台`, separate from the source code repository. Projects share the English guides and `scripts/`. Reference files in `knowledge/` are grouped by project ID. When creating a project's reference folder, TransBridge copies the previous workspace into its `legacy/` subfolder if available. It looks for a verified Documents workspace first, then checks AppData. The original folder and user edits stay intact. If you customized the connection instructions, review the startup steps. Codex may ask you to trust the folder or allow a command to run.

These subfolders organize files. Scripts retain their host permissions and may access other files or share queried text with an external model. Keep connection commands and credentials out of the shared workspace. If OneDrive syncs Documents, it may also sync this folder.

## Updating translations with Codex

In either chat, specify the files and where to stop. Try “Compare the new original, the previous original and the previous translation. Show only the entries that need review.” You can then supply translations, keep the original text or retry failed entries before building a local ZIP or 7z. Analysis alone skips the translation model. Configure a translation model in TransBridge to translate missing entries automatically.

After connecting your Nexus Mods account, try “Check for updates to this project's original files. Don't download anything yet.” You can then choose a version to download and review how replacing the source files would affect each translation version. The migration preview saves the current project first. After the update and reload, ask Codex to verify the project, translation version and file again in the same chat.

To prepare a release, try “Preview the update using the archive we just built. Show the account, target page, file, version and warnings.” A preview uploads nothing. Codex should submit only after you explicitly confirm that preview in chat. If the outcome is unclear, check the release history before retrying.

Online Nexus access is currently limited to source builds and designated test builds. Live account verification and public distribution are pending. See [Nexus Mods support (Chinese)](docs/requirements/nexus-mods-integration.md).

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
