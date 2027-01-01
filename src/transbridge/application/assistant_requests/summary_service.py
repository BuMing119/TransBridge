# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read authoritative request history from the Session transcript."""

from transbridge.persistence.v2.ids import SessionId, SessionRef

from .history_scope import assign_history_requests
from .model_scope import scoped_history, scoped_state
from .transcript import TranscriptManifest


class RequestSummaryService:
    def __init__(self, requests):
        self.requests = requests

    def _history(self, snapshot, state):
        records = snapshot.backend_messages()
        manifest = TranscriptManifest.from_dict(snapshot.transcript_data())
        if self.requests.transcript_store is not None and manifest.segments:
            records = []
            for message in self.requests.transcript_store.read(snapshot.ref.identity.value, manifest):
                value = message.to_dict()
                record = {
                    **value["metadata"],
                    "message_id": message.message_id,
                    "sequence": message.sequence,
                    "role": message.role,
                    "content": value["content"],
                }
                for key in ("tool_calls", "tool_call_id", "request_id", "request_revision"):
                    if value.get(key):
                        record[key] = value[key]
                records.append(record)
        return assign_history_requests(
            records,
            self.requests.requests(state),
            {**state.get("result_owners", {}), **state.get("message_owners", {})},
        )

    def sources(self, snapshot, state, request):
        """Filter before any context projection, including the final rebase and publication check."""
        history = scoped_history(state, self._history(snapshot, state), request.model_binding)
        return scoped_state(state, request.model_binding), history

    def prepared_material(self, context, request_id):
        """Validate against one saved history off the GUI thread; return its exact projection."""
        snapshot = self.requests.lifecycle.read_session(SessionRef(SessionId(context.session_id)), context)
        state = snapshot.assistant_data()
        request = next((r for r in self.requests.requests(state) if r.request_id == request_id), None)
        if request is None:
            return []
        return self.sources(snapshot, state, request)[1]
