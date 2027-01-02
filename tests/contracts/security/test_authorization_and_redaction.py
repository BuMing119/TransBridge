from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
from types import MappingProxyType

import pytest

from transbridge.application.security import (
    ConfirmationAuthority,
    PathAuthorizationPolicy,
    PathGrant,
    SecretRedactor,
)


def test_absolute_and_relative_paths_are_checked_against_the_explicit_root(tmp_path: Path) -> None:
    target = tmp_path / "Unicode-数据.txt"
    target.write_text("safe", encoding="utf-8")
    policy = PathAuthorizationPolicy((PathGrant(tmp_path),))

    assert policy.authorize(target).allowed
    assert policy.authorize(target.name, working_directory=tmp_path).allowed
    assert policy.authorize(target.name).code == "PATH_BASE_REQUIRED"
    assert PathAuthorizationPolicy(()).authorize(target).code == "PATH_OUTSIDE_GRANT"


def test_path_escape_and_symlink_escape_are_denied(tmp_path: Path) -> None:
    root = tmp_path / "grant"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    policy = PathAuthorizationPolicy((PathGrant(root),))

    assert not policy.authorize(secret).allowed
    link = root / "escape-link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation is unavailable: {exc}")
    decision = policy.authorize(link / "secret.txt")
    assert not decision.allowed
    assert decision.code == "PATH_OUTSIDE_GRANT"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction contract")
def test_junction_escape_is_denied(tmp_path: Path) -> None:
    root = tmp_path / "grant"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    link = root / "escape-junction"
    created = subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
        capture_output=True,
        check=False,
        text=True,
    )
    if created.returncode != 0:
        pytest.skip(f"junction creation is unavailable: {created.stderr}")

    decision = PathAuthorizationPolicy((PathGrant(root),)).authorize(link / "secret.txt")

    assert not decision.allowed
    assert decision.code == "PATH_OUTSIDE_GRANT"


def test_creation_requires_create_grant_and_canonical_parent(tmp_path: Path) -> None:
    readonly = PathAuthorizationPolicy((PathGrant(tmp_path, allow_create=False),))
    writable = PathAuthorizationPolicy((PathGrant(tmp_path, allow_create=True),))
    target = tmp_path / "new.json"

    assert not readonly.authorize(target, for_creation=True).allowed
    assert writable.authorize(target, for_creation=True).allowed


def test_confirmation_token_is_owner_request_bound_and_one_use() -> None:
    authority = ConfirmationAuthority()
    token = authority.issue(owner_id="owner-a", request_hash="reviewed-request")

    assert (
        authority.consume(token, owner_id="owner-b", request_hash="reviewed-request").code
        == "CONFIRMATION_OWNER_CHANGED"
    )
    assert authority.consume(token, owner_id="owner-a", request_hash="reviewed-request").code == "CONFIRMATION_REPLAYED"

    changed = authority.issue(owner_id="owner-a", request_hash="reviewed-request")
    assert (
        authority.consume(changed, owner_id="owner-a", request_hash="different").code == "CONFIRMATION_REQUEST_CHANGED"
    )


def test_confirmation_timeout_is_fail_closed() -> None:
    now = [10.0]
    authority = ConfirmationAuthority(ttl_seconds=5, clock=lambda: now[0])
    token = authority.issue(owner_id="owner", request_hash="request")
    now[0] = 16.0

    decision = authority.consume(token, owner_id="owner", request_hash="request")

    assert not decision.allowed
    assert decision.code == "CONFIRMATION_EXPIRED"


def test_confirmation_replay_is_rejected_after_a_successful_consumption() -> None:
    authority = ConfirmationAuthority()
    token = authority.issue(owner_id="owner", request_hash="reviewed-request")

    assert authority.consume(token, owner_id="owner", request_hash="reviewed-request").allowed
    assert authority.consume(token, owner_id="owner", request_hash="reviewed-request").code == "CONFIRMATION_REPLAYED"


def test_redactor_is_fail_closed_for_mapping_and_custom_dataclass() -> None:
    canary = "short-secret-canary"

    @dataclass(init=False)
    class PositionalSecret:
        token: str

        def __init__(self, token, /):
            self.token = token

    payload = MappingProxyType({"token": canary, "nested": PositionalSecret(canary)})

    redacted = SecretRedactor.default().redact(payload)

    assert canary not in repr(redacted)
    assert redacted["token"] == SecretRedactor.REDACTED
    assert redacted["nested"]["token"] == SecretRedactor.REDACTED
