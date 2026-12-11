# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..postprocess_snapshot import ReportSnapshot


@dataclass(frozen=True, slots=True)
class ReportRenderResult:
    renderer: str
    size: int
    sha256: str
    artifact_path: str | None = None
    content: bytes = b""

    @property
    def fingerprint(self) -> str:
        return self.sha256


class ReportRendererPort(Protocol):
    name: str

    def render(self, snapshot: ReportSnapshot, *, base_dir: Path | None = None) -> ReportRenderResult: ...


@dataclass(frozen=True, slots=True)
class ReportRenderOutcome:
    artifacts: tuple[ReportRenderResult, ...]
    produced: int
    failed: int
    run_id: str
