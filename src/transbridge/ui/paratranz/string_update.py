# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Payload shared by single-string saves and confirmed batch synchronization."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StringUpdate:
    translation: str
    stage: int

    def payload(self) -> dict:
        return {"translation": self.translation, "stage": self.stage}

    def send(self, api, project_id: int, string_id: int):
        return api.update_string(project_id, string_id, self.payload())
