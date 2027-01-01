# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline salvage of proofread channels and legacy logs without publishing results."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from transbridge.application.io import EntryKey, EntryRevision
from transbridge.application.local_logs import read_requests
from transbridge.application.local_logs.protection import read_lock

from .postprocess_snapshot import PostProcessCandidate
from .proofread_response import apply_proofread_response


def recover_proofread_logs(directory: Path) -> dict:
    with read_lock(Path(directory)):
        return _recover(Path(directory))


def _recover(directory: Path) -> dict:
    """Keep individually validated responses, including valid subsets of error logs.

    Legacy logs omit the model and version identity. This evidence therefore cannot
    seed an execution checkpoint automatically, and still needs terminology review.
    """
    recovered = {}
    counts = Counter()
    requests = None
    for path in sorted(Path(directory).glob("proofread_call_*.log"), key=_call_number):
        counts["files"] += 1
        try:
            text = path.read_text(encoding="utf-8")
            references = re.findall(r"(?m)^\[REQUEST ID\] ([a-f0-9]{32})$", text.split("[RESPONSE FROM LLM]", 1)[0])
            if references:
                if requests is None:
                    requests = {}
                    try:
                        for call_id, parameters in read_requests(directory):
                            requests[call_id] = parameters
                    except (KeyError, IndexError, TypeError, ValueError, OSError):
                        # A crash can truncate the last event. Earlier, complete
                        # request materials remain valid for offline review.
                        counts["incomplete_request_log"] += 1
                messages = _request_messages(requests[references[-1]])
            else:
                request_text = text.split("max_tokens=", 1)[1].split("\n", 1)[1].lstrip()
                messages, _ = json.JSONDecoder().raw_decode(request_text)
            systems = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
            if "You proofread translations" not in systems:
                counts["other_phase"] += 1
                continue
            payload = json.loads(next(m["content"] for m in messages if m.get("role") == "user"))
            items = payload["entries"]
            inputs = tuple(
                PostProcessCandidate(
                    run_id="legacy-log-recovery",
                    entry_key=EntryKey.from_dict(item["entry_key"]),
                    before_revision=EntryRevision(0),
                    original=item["original"],
                    before_text=item["current_translation"],
                    text=item["current_translation"],
                    stage=0,
                    context=item.get("context", ""),
                )
                for item in items
            )
            marker = "[INVALID RESPONSE FROM LLM]" if "[INVALID RESPONSE FROM LLM]" in text else "[RESPONSE FROM LLM]"
            response = text.split(marker, 1)[1]
            response = re.split(r"\n\[(?:REQUEST BUDGET|END CALL|ERROR|EMPTY RESPONSE)\]", response, maxsplit=1)[0]
            parsed = apply_proofread_response(inputs, response.strip(), phase="proofread")
            counts["checked_calls"] += 1
            by_key = {EntryKey.from_dict(item["entry_key"]): item for item in items}
            for candidate in parsed.candidates:
                if not candidate.accepted or "proofread" not in candidate.phases:
                    counts["invalid_entries"] += 1
                    continue
                item = by_key[candidate.entry_key]
                identity = json.dumps(
                    {
                        k: item.get(k)
                        for k in (
                            "entry_key",
                            "original",
                            "current_translation",
                            "context",
                            "terms",
                        )
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
                key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
                recovered[key] = {
                    "entry_key": candidate.entry_key.to_dict(),
                    "original": candidate.original,
                    "before": candidate.before_text,
                    "candidate": candidate.text,
                    "context": candidate.context,
                    "terms": item.get("terms", {}),
                    "log_file": path.name,
                }
        except (KeyError, IndexError, TypeError, ValueError, StopIteration, OSError):
            counts["unreadable_calls"] += 1
    counts["recovered_entries"] = len(recovered)
    counts["changed_entries"] = sum(item["candidate"] != item["before"] for item in recovered.values())
    return {
        "schema": "transbridge.proofread-log-recovery.v1",
        "source": str(Path(directory).resolve()),
        "requires_identity_and_terminology_validation": True,
        "counts": dict(counts),
        "entries": list(recovered.values()),
    }


def _call_number(path: Path) -> int:
    match = re.search(r"_(\d+)\.log$", path.name)
    return int(match[1]) if match else 0


def _request_messages(parameters: dict) -> list[dict]:
    """Read the actual OpenAI or Anthropic payload without rebuilding any prompt."""
    messages = []
    if "system" in parameters:
        messages.append({"role": "system", "content": parameters["system"]})
    messages.extend(dict(item) for item in parameters.get("messages", parameters.get("input", ())))
    for message in messages:
        if isinstance(message["content"], list):
            message["content"] = "".join(part.get("text", "") for part in message["content"])
    return messages
