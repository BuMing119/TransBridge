# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Encode only the immutable preview and typed receipts, never a transport or response."""

from dataclasses import asdict
import json
import sqlite3

from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, Selection
from transbridge.application.nexus.fomod import from_dict as fomod_from_dict
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.application.nexus.release_archive import ReleaseArchive
from transbridge.application.nexus.release_plan import ReleaseMetadata, ReleasePlan, ReleaseScope
from transbridge.persistence.project_store.entry_codec import encode_json, immutable_json


def _validate(value: object) -> None:
    if isinstance(value, str):
        validate_public_text(value)
    elif isinstance(value, dict):
        for item in value.values():
            _validate(item)
    elif isinstance(value, tuple | list):
        for item in value:
            _validate(item)


def encode_intent(intent: ReleaseIntent) -> str:
    data = intent.plan().to_dict()
    _validate(data)
    return encode_json(data)


def _decode_intent(payload: str) -> ReleaseIntent:
    data = json.loads(payload)
    selection = data["selection"]
    archive = data["archive"]
    archive["members"] = tuple(archive["members"])
    if archive.get("fomod") is not None:
        archive["fomod"] = fomod_from_dict(archive["fomod"])
    return ReleaseIntent.from_plan(
        ReleasePlan(
            account=NexusAccount(**data["account"]),
            selection=Selection(
                page=ModPage(**selection["page"]),
                file=ModFile(**selection["file"]) if selection["file"] else None,
                files=tuple(ModFile(**value) for value in selection["files"]),
                version=FileVersion(**selection["version"]) if selection["version"] else None,
                versions=tuple(FileVersion(**value) for value in selection["versions"]),
            ),
            archive=ReleaseArchive(**archive),
            metadata=ReleaseMetadata(**data["metadata"]),
            scope=ReleaseScope(**{key: immutable_json(value) for key, value in data["scope"].items()}),
            confirmed_digest=data["confirmed_digest"],
        )
    )


def encode_progress(record: ReleaseRecord) -> str:
    return encode_json({
        "run_id": record.run_id,
        "steps": [asdict(step) for step in record.steps],
        "upload_id": record.upload_id,
        "file_id": record.file_id,
        "version_id": record.version_id,
        "game_scoped_id": record.game_scoped_id,
        "previous_entries": record.previous_entries,
        "updated_at": record.updated_at,
    })


def decode_record(row: sqlite3.Row) -> ReleaseRecord:
    data = json.loads(row["progress"])
    data["steps"] = tuple(ReleaseStep(**step) for step in data["steps"])
    data["previous_entries"] = immutable_json(data["previous_entries"])
    intent = _decode_intent(row["intent"])
    if (
        row["account_id"] != intent.plan().account.account_id
        or row["project_id"] != intent.plan().scope.project_id
        or row["mod_id"] != intent.plan().selection.page.mod_id
        or row["target"] != intent.target
        or intent.plan().confirmed_digest != intent.plan().request_digest
        or tuple(step.step for step in data["steps"]) != intent.steps
    ):
        raise ValueError("本机发布记录与确认时的内容不符，请到官网查看发布结果。")
    return ReleaseRecord(row["release_id"], intent=intent, created_at=row["created_at"], **data)
