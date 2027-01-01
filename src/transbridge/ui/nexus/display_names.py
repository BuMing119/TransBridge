# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Human-readable choices for the active project's Nexus pages."""

from collections import Counter
from pathlib import Path


def source_labels(sources: tuple[dict, ...]) -> dict[str, str]:
    names = {
        source["source_id"]: source.get("display_name") or Path(source.get("location") or "").name or f"文件 {index}"
        for index, source in enumerate(sources, 1)
    }
    counts = Counter(names.values())
    seen = Counter()
    for key, name in names.items():
        if counts[name] > 1:
            seen[name] += 1
            names[key] = f"{name}（{seen[name]}）"
    return names


def profile_labels(factory, project_id: str) -> dict[str, str]:
    """Read published profiles from a worker, never while populating a widget."""
    service = factory.profile_service_for(project_id)
    return {
        profile.profile_id: profile.name
        for profile in service.list_profile_summaries(project_id)
        if profile.latest_published_revision is not None
    }
