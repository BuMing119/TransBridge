# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Mapping
import json
import os
from pathlib import Path
from typing import Any

from .bundle import BUNDLE_SCHEMA_VERSION, FORMAL_SCENARIOS, TerminologyBenchmarkBundleArtifact
from .evaluator import TerminologyBenchmarkBundleEvaluator
from .loader import TerminologyBenchmarkBundleLoader
from .manifest import (
    decode_additional_checks,
    load_manifest,
    metric_path,
    object_digest,
    validate_digest_bound_object,
    validate_manifest,
)


def write_benchmark_bundle(
    regular_directory: str | Path,
    stress_directory: str | Path,
    supplemental_evidence_path: str | Path,
    output: str | Path,
    *,
    overwrite: bool = False,
) -> TerminologyBenchmarkBundleArtifact:
    """Create one self-validating bundle from two complete scenario directories."""

    target = Path(output)
    if target.exists() and not overwrite:
        raise FileExistsError(f"benchmark bundle already exists: {target}")
    supplemental = json.loads(Path(supplemental_evidence_path).read_text(encoding="utf-8"))
    validate_digest_bound_object(supplemental, BUNDLE_SCHEMA_VERSION, "supplemental evidence")
    metrics = supplemental.get("supplemental_metrics")
    additional = supplemental.get("additional_checks", [])
    if not isinstance(metrics, dict) or not isinstance(additional, list):
        raise ValueError("supplemental evidence requires metrics and additional checks")

    sources: list[Path] = []
    manifests: list[Mapping[str, Any]] = []
    for scale, directory in (("regular", Path(regular_directory)), ("stress", Path(stress_directory))):
        for scenario in FORMAL_SCENARIOS:
            source = directory / f"{scenario}.json"
            manifest = load_manifest(source)
            validate_manifest(manifest)
            if metric_path(manifest, "dataset", "spec", "name") != scale or manifest.get("scenario") != scenario:
                raise ValueError(f"formal manifest is in the wrong bundle slot: {source}")
            sources.append(source.resolve())
            manifests.append(manifest)
    decoded_additional = decode_additional_checks(additional)
    preview = TerminologyBenchmarkBundleEvaluator().evaluate(manifests, metrics, decoded_additional)
    if preview.diagnostics:
        raise ValueError("benchmark bundle inputs are inconsistent: " + ";".join(preview.diagnostics))

    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "manifests": [Path(os.path.relpath(source, target.parent)).as_posix() for source in sources],
        "supplemental_metrics": metrics,
        "additional_checks": additional,
    }
    digest = object_digest(payload)
    target.write_text(
        json.dumps({**payload, "artifact_digest": digest}, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    loaded = TerminologyBenchmarkBundleLoader().load(target)
    if loaded.diagnostics:
        raise RuntimeError("generated benchmark bundle failed self-validation: " + ";".join(loaded.diagnostics))
    return TerminologyBenchmarkBundleArtifact(target, digest, loaded)
