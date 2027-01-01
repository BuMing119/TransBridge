"""Reproducible staging benchmark. Limit I/O by observable work, not wall-clock thresholds."""

from pathlib import Path
from statistics import median
from time import perf_counter

import pytest

from transbridge.application.fomod import ArtifactRef, DirectCommitGuard, FomodRunSpec, StageContext
from transbridge.application.fomod.review import ReviewOptions, ReviewSession
from transbridge.fomod.stages import fingerprint
from transbridge.fomod.stages.build import BuildStage
from transbridge.fomod.stages.filter import FilterStage


@pytest.mark.slow
@pytest.mark.parametrize("analyze", [False, True])
def test_large_distribution_scans_once_per_stage(tmp_path, monkeypatch, record_property, analyze):
    root = tmp_path / "source"
    root.mkdir()
    for branch in range(60):
        directory = root / str(branch)
        directory.mkdir()
        (directory / "Patch.esp").write_bytes(b"esp")
        (directory / "Large.bsa").write_bytes(bytes(524288))
        for resource in range(4):
            (directory / f"{resource}.nif").write_bytes(bytes(16384))
    payload_size = 60 * (3 + 524288 + 4 * 16384)
    xml = tmp_path / "xml-report.json"
    xml.write_text('{"files":[]}')
    original_walk = Path.rglob
    original_read = fingerprint.hash_file
    timings = []

    def observe_walk(path, *args, **kwargs):
        nonlocal walks
        if path == root:
            walks += 1
        return original_walk(path, *args, **kwargs)

    def observe_read(path):
        nonlocal read_bytes
        if path.is_relative_to(root):
            read_bytes += path.stat().st_size
        return original_read(path)

    monkeypatch.setattr(Path, "rglob", observe_walk)
    monkeypatch.setattr(fingerprint, "hash_file", observe_read)
    options = ReviewOptions(analyze_only=analyze)
    for trial in range(3):
        workspace = tmp_path / f"run{trial}"
        workspace.mkdir()
        spec = FomodRunSpec(workspace.name, "new.zip", "digest", "out.zip", "zh_CN", "config", options=options)
        artifacts = {
            "xml_root": ArtifactRef("xml_root", "directory", str(root)),
            "xml_fidelity_report": ArtifactRef("xml_fidelity_report", "file", str(xml)),
        }
        context = StageContext(spec, workspace, artifacts, None, DirectCommitGuard(), ReviewSession(options))
        walks = read_bytes = 0
        start = perf_counter()
        filtered = FilterStage().execute(context)
        if not analyze:
            artifacts["filter_manifest"] = filtered.artifacts[0]
            BuildStage().execute(context)
        timings.append(perf_counter() - start)
        assert walks == (1 if analyze else 2)
        assert read_bytes == (0 if analyze else 2 * payload_size)
        assert dict(filtered.metrics) == {"kept_count": 60, "stripped_count": 300, "kept_bytes": 180}
        if not analyze:
            output = workspace / "build"
            assert {item.relative_to(output).as_posix() for item in output.rglob("*") if item.is_file()} == {
                f"{branch}/Patch.esp" for branch in range(60)
            }
    record_property("median_seconds", median(timings))
    record_property("source_fingerprint_bytes", read_bytes)
    record_property("source_walks", walks)
