# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
import inspect
import json
from pathlib import Path
from typing import Protocol

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity
from transbridge.application.fomod import ArtifactRef, FomodStageId, StageContext, StageResult
from transbridge.fomod.xml_fidelity import XmlFidelityReport, find_fomod_xml_files, parse_fomod_xml, patch_and_validate

from .cancellation import raise_if_cancelled


class XmlTranslationPort(Protocol):
    def translate_xml(
        self,
        new_root: Path,
        old_root: Path | None,
        *,
        target_locale: str,
        ai_enabled: bool,
        cancellation: object | None,
    ) -> XmlTranslationSummary: ...


@dataclass(frozen=True, slots=True)
class XmlTranslationSummary:
    reports: tuple[XmlFidelityReport, ...] = ()

    @property
    def translated(self) -> bool:
        return any(report.changed_nodes for report in self.reports)


class XmlStage:
    stage_id = FomodStageId.XML
    required_artifacts = ("translated_root",)

    def __init__(self, port: XmlTranslationPort | None = None) -> None:
        self._port = port

    def execute(self, context: StageContext) -> StageResult:
        raise_if_cancelled(context.cancellation)
        new_root = Path(context.require("translated_root").location)
        old_root = Path(context.require("old_root").location) if context.spec.old_archive is not None else None
        if context.spec.options.scope == "plugins":
            summary = XmlTranslationSummary()
            translated = False
        elif self._port is not None:
            parameters = inspect.signature(self._port.translate_xml).parameters
            options = {
                "target_locale": context.spec.target_locale,
                "cancellation": context.cancellation,
            }
            if "ai_enabled" in parameters:
                options["ai_enabled"] = context.spec.ai_enabled and not context.spec.options.analyze_only
            if "context" in parameters:
                options["context"] = context
            result = self._port.translate_xml(new_root, old_root, **options)
            summary = result if isinstance(result, XmlTranslationSummary) else XmlTranslationSummary()
            translated = summary.translated or result is True
        else:
            reports = []
            for path in find_fomod_xml_files(new_root):
                snapshot = parse_fomod_xml(path.read_bytes())
                _, report = patch_and_validate(snapshot, ())
                reports.append(report)
            summary = XmlTranslationSummary(tuple(reports))
            translated = summary.translated
        diagnostics = tuple(diagnostic for report in summary.reports for diagnostic in report.diagnostics)
        if not summary.reports:
            diagnostics = (
                *diagnostics,
                Diagnostic(
                    "FOMOD_XML_NOT_PRESENT",
                    "No supported FOMOD XML metadata file was present",
                    severity=DiagnosticSeverity.INFO,
                ),
            )
        raise_if_cancelled(context.cancellation)
        report_path = context.workspace / "xml-fidelity-report.json"
        report_path.write_text(
            json.dumps(
                {
                    "policy_version": "fomod-xml-semantic-v2",
                    "files": [report.to_dict() for report in summary.reports],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        return StageResult.completed(
            self.stage_id,
            artifacts=(
                ArtifactRef("xml_root", "xml-updated-staging-directory", str(new_root)),
                ArtifactRef("xml_fidelity_report", "xml-fidelity-report", str(report_path)),
            ),
            diagnostics=diagnostics,
            metrics=(
                ("translated", translated),
                ("xml_files", len(summary.reports)),
                ("changed_nodes", sum(len(item.changed_nodes) for item in summary.reports)),
                ("target_locale", context.spec.target_locale),
            ),
        )
