# TransBridge Agent Guide

## Authorization to edit

- Wait for an explicit request to make changes before editing repository files. Treat screenshots, feedback, and requests such as “看看” as requests for read-only analysis.
- Keep edits within the requested scope. For example, “补齐文档” authorizes documentation changes only.

## Project scope

- TransBridge (TB) is a desktop localization workbench for Bethesda game mods. It manages projects, terminology, translation, review, file conversion and export, with xTranslator, ESP-ESM Translator and ParaTranz integration.
- Production code lives in `src/transbridge/`; tests live in `tests/`; one-off utilities live in `scripts/`.
- Keep domain and conversion logic independent of PyQt UI code. Add application or entry-point wiring only at the appropriate boundary.
- CLI entry point: `transbridge.cli:main`; MCP entry point: `transbridge.entrypoints.mcp:main`.

## External agents and model inference

- Evaluate three capabilities separately: opening an agent, letting it operate TB through the workbench SDK, and letting TB request text inference from its runtime (harness). Opening an agent leaves the translation provider unchanged.
- TB owns batch selection, prompts, terminology, validation, retries, review and merge. Use `translation.start` for batch translation and proofreading. Reserve direct SDK edits for targeted changes.
- The desktop and SDK share the workflow. Desktop jobs and SDK calls without an agent use the saved API. From Codex, pass `agent="codex"` separately to `translation.preview` and `translation.start` for a one-off job using local Codex App Server and ChatGPT sign-in. Codex chooses the model and effort. Keep Agent choices out of desktop settings, task controls and reusable presets. Preserve task recovery and model logs.
- When assessing a new harness, verify support for programmatic inference with the user's existing subscription or configured API separately. Keep credentials with their owner. See the [architecture](docs/dev/ARCHITECTURE.md) and [integration and acceptance guide](docs/dev/external-agent-integration.md).

## Environment and commands

- Target Python is 3.12 or later; use the repository's existing `uv` environment and lockfile.
- Run focused tests first: `uv run pytest tests/<relevant-path> -q`.
- Before handoff, run relevant tests plus `uv run ruff check src tests` and `uv run ruff format --check src tests` when practical.
- Pytest markers: use `slow` for lengthy tests, `integration` for external-system integration, and `llm` only for tests requiring an LLM API.

## Code conventions

- Follow `pyproject.toml`: Ruff formatting, double quotes, 120-character lines, and sorted imports.
- Keep changes small and local; preserve public APIs and file-format fidelity unless the task explicitly changes them.
- Do not reinvent the wheel: reuse existing project capabilities, standard-library features, and suitable existing dependencies before writing custom implementations.
- Do not introduce hashing without a concrete need. Prefer direct comparisons or other non-hash validation whenever they meet the requirement; use hash-based verification only when necessary and explain why.
- When correcting code, configuration, or documentation, update the canonical source at the root cause and remove superseded or contradictory content. Do not append compensating notes, overrides, duplicated clauses, or patch-layer workarounds unless the artifact is explicitly historical or incremental (such as a changelog or migration record), or compatibility requires it; document any required temporary layer and its removal condition.
- Add or update focused regression tests for behavior changes and bug fixes.
- Keep UI work responsive: place long-running work in the established worker/coordinator patterns rather than blocking the Qt event loop.
- Do not silently swallow exceptions. Provide actionable context and retain the original cause where appropriate.

## Code size and responsibility

- Group code by domain within existing layers. Give each independently maintained behavior class its own descriptively named module by default. Local request and result records, protocols, and exceptions can stay with their owner. Keep related pure functions together.
- When one feature has several collaborating implementations, group them in a feature package. Keep its public imports in `__init__.py` and import sibling implementations directly inside the package. Preserve existing public paths when converting a module to a package. A single cohesive implementation can remain a module.
- Keep each business decision in one place. Components that enforce different policies may share a locator or parser without sharing their write or conflict policy. Keep deterministic rules testable independently of storage, model clients, or Qt.
- Give each mutable state one owner. Change related values (such as entries, indexes, and revisions) through the same command or transaction. Queries must not mutate business state. A command may return its committed revision, diagnostics, or result.
- Consume public operations across modules. Pass the capabilities or values a consumer needs, avoid passing a whole host to traverse private fields, and keep domain and application modules free of UI imports. A callback can deliver a result without reversing the import direction.
- Use a class for shared state, invariants, or a resource lifecycle. Use functions for independent computations and one-off assembly; request and result data may be plain records. Keep per-run state local to the operation. Prefer composition; introduce a protocol where consumers need a replaceable boundary.
- Keep orchestration readable at one level of detail. Extract a named step when changing its internals requires understanding unrelated stages. Use early exits when they clarify cleanup. Prefer keyword-only options for ambiguous arguments and introduce a parameter object only when its fields form a domain concept.
- A file over 500 physical lines or a primary class over 30 methods requires a responsibility review. Over 700 lines or 40 methods must normally be split before further expansion.
- Do not add new responsibilities to code already above these thresholds. Small, local bug fixes may remain in place, but new features should be extracted as complete, independently testable slices.
- Split by responsibility and data flow, with explicit public interfaces between modules. Do not hide size in generic helpers, miscellaneous modules, mixins, deep inheritance, or a replacement god Controller/Manager.
- Preserve public interfaces and observable behavior during extraction, and verify the split with focused regression tests.
- Generated code, third-party code, and data-only declaration files are exempt from the numeric thresholds.
- If a safe split is not currently practical, document the reason, risk, and concrete condition for revisiting the exception.

## Repository hygiene

- Do not commit credentials, user translation data, build artifacts, virtual environments, caches, or temporary QA directories.
- At the end of a task, remove temporary files and directories created by that task (such as task-specific `.tmp-*` or `qa-tmp-*` paths). Verify their ownership first; never remove pre-existing user files or shared temporary directories.
- Treat `uv.lock`, package/build configuration, and installer files as intentional changes: modify them only when required by the task.
- Preserve unrelated working-tree changes. Do not use destructive Git commands without explicit user approval.
- Reuse the repository's existing `.agents` / `.codex` workflow assets when a task calls for their corresponding process.

## Completion expectations

- State which validation commands were run and any checks intentionally not run.
- Summarize user-visible behavior changes and note compatibility or migration implications when applicable.
