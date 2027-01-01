# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Only editable fields cross sessions. Every release still requires a new preflight."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from transbridge.application.io.publish.filesystem import OsPublishFilesystem

from .contracts import GAME_DOMAIN, NexusAccount, NexusError, Selection

if TYPE_CHECKING:
    from .release_plan import ReleaseMetadata, ReleasePlan, ReleaseScope


@dataclass(frozen=True, slots=True)
class DraftTarget:
    account_id: int
    page_id: int
    mod_id: str
    file_id: str | None
    project_id: str | None
    translation_version: str | None
    scheme_id: str | None
    source_ids: tuple[str, ...]

    @classmethod
    def capture(cls, account: NexusAccount, selection: Selection, scope: ReleaseScope) -> DraftTarget:
        page = selection.page
        file = selection.file
        if page.game_domain != GAME_DOMAIN or not page.can_publish or (file and file.mod_id != page.mod_id):
            raise NexusError("未能确认发布权限，请检查账号和所选文件。")
        return cls(
            account.account_id,
            page.page_id,
            page.mod_id,
            file.file_id if file else None,
            scope.project_id,
            scope.translation_version,
            scope.scheme_id,
            tuple(sorted(scope.source_ids)),
        )


@dataclass(frozen=True, slots=True)
class ReleasePreset:
    category: str
    description: str
    template: str

    def apply(self, current: ReleaseMetadata) -> ReleaseMetadata:
        return replace(current, category=self.category, description=self.description)


@dataclass(frozen=True, slots=True)
class ReleaseDraft:
    name: str
    version: str
    category: str
    description: str
    changelog: str
    archive_path: str
    archive_sha256: str

    @classmethod
    def capture(cls, plan: ReleasePlan) -> ReleaseDraft:
        metadata = plan.metadata
        return cls(
            metadata.name,
            metadata.version,
            metadata.category,
            metadata.description,
            metadata.changelog,
            plan.archive.path,
            plan.archive.sha256,
        )

    def restore(self, current: ReleaseMetadata) -> ReleaseMetadata:
        # Use the current archive/sync defaults. Page edits need an up-to-date diff.
        return replace(
            current,
            name=self.name,
            version=self.version,
            category=self.category,
            description=self.description,
            changelog=self.changelog,
            summary=None,
            page_description=None,
        )

    def check_archive(self) -> None:
        """Check the existing export fingerprint before re-selecting the local file."""
        path = Path(self.archive_path)
        if not path.is_absolute() or path.drive.startswith("\\\\") or path.suffix.casefold() not in {".zip", ".7z"}:
            raise NexusError("请先选择本地汉化包，再恢复草稿。")
        try:
            if not path.is_file() or path.is_symlink():
                raise NexusError("找不到草稿中的汉化包。若已移动，请重新选择。")
            if OsPublishFilesystem().fingerprint(str(path)).sha256 != self.archive_sha256:
                raise NexusError("草稿中的汉化包已有变化，请重新选择并检查。")
        except OSError as exc:
            raise NexusError("无法读取汉化包，请检查文件权限。") from exc
