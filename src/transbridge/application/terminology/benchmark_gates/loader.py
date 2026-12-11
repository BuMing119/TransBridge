# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import json
from pathlib import Path

from ..feature_gates import TerminologyReleaseEvidence
from .bundle import BUNDLE_SCHEMA_VERSION, TerminologyBenchmarkBundleResult
from .evaluator import TerminologyBenchmarkBundleEvaluator
from .manifest import decode_additional_checks, load_manifest, validate_digest_bound_object


class TerminologyBenchmarkBundleLoader:
    """Load a digest-bound bundle and every digest-bound scenario manifest."""

    def load(self, path: str | Path | None) -> TerminologyBenchmarkBundleResult:
        if path is None or not str(path).strip():
            return _failed_bundle("benchmark-bundle-path-not-configured")
        target = Path(path)
        try:
            bundle = json.loads(target.read_text(encoding="utf-8"))
            validate_digest_bound_object(bundle, BUNDLE_SCHEMA_VERSION, "benchmark bundle")
            manifest_paths = bundle.get("manifests")
            if not isinstance(manifest_paths, list) or not manifest_paths:
                raise ValueError("benchmark bundle manifests must be a non-empty list")
            manifests = tuple(load_manifest((target.parent / str(item)).resolve()) for item in manifest_paths)
            supplemental = bundle.get("supplemental_metrics", {})
            if not isinstance(supplemental, dict):
                raise ValueError("supplemental metrics must be an object")
            additional = decode_additional_checks(bundle.get("additional_checks", []))
            return TerminologyBenchmarkBundleEvaluator().evaluate(manifests, supplemental, additional)
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return _failed_bundle(f"benchmark-bundle-invalid:{type(exc).__name__}")


def _failed_bundle(diagnostic: str) -> TerminologyBenchmarkBundleResult:
    return TerminologyBenchmarkBundleResult(TerminologyReleaseEvidence(), (), (diagnostic,), False, False)
