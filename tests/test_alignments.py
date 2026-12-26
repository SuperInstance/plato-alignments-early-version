"""Tests for the plato_alignments package.

Covers the alignment artifact (id derivation, compression) and the alignment
registry (capture, persistence, summon, listing and filtering).
"""
import json
from types import SimpleNamespace

import pytest

from plato_alignments import AlignmentArtifact, AlignmentRegistry


def _snapshot(t=0.042, w=0.95, residual=0.003):
    return SimpleNamespace(t=t, w=w, residual=residual)


def test_artifact_id_is_a_deterministic_hash_of_the_context():
    context = {"tiles": ["A"], "embeddings": [[0.1, -0.3]]}
    first = AlignmentArtifact("agent", "forge", context, _snapshot(), "desc")
    second = AlignmentArtifact("agent", "forge", context, _snapshot(), "desc")

    assert first.id == second.id
    assert len(first.id) == 16
    assert all(char in "0123456789abcdef" for char in first.id)


def test_artifact_compress_rounds_the_calibration_snapshot():
    artifact = AlignmentArtifact(
        "forge_agent",
        "forge",
        {"a": 1, "b": 2},
        _snapshot(t=0.0421234, w=0.9512345, residual=0.0031234),
        "forge constraint optimization",
    )

    compressed = artifact.compress()
    assert compressed["id"] == artifact.id
    assert compressed["agent"] == "forge_agent"
    assert compressed["room"] == "forge"
    assert compressed["description"] == "forge constraint optimization"
    assert compressed["snapshot_t"] == pytest.approx(0.0421)
    assert compressed["snapshot_w"] == pytest.approx(0.9512)
    assert compressed["snap_residual"] == pytest.approx(0.003123)
    assert compressed["context_keys"] == ["a", "b"]
    assert compressed["summon_count"] == 0


def test_compress_truncates_context_keys_to_eight():
    context = {f"key{index}": index for index in range(20)}
    artifact = AlignmentArtifact("agent", "forge", context, _snapshot(), "desc")

    assert artifact.compress()["context_keys"] == [f"key{index}" for index in range(8)]


def test_capture_stores_the_artifact_and_persists_it_to_disk(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))

    artifact_id = registry.capture("forge_agent", "forge", {"tiles": ["A"]}, _snapshot(), "forge constraint")

    assert artifact_id in registry.artifacts
    stored = tmp_path / f"{artifact_id}.json"
    assert stored.exists()
    payload = json.loads(stored.read_text())
    assert payload["id"] == artifact_id
    assert payload["agent"] == "forge_agent"
    assert payload["room"] == "forge"


def test_capturing_the_same_context_yields_the_same_artifact(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))

    first = registry.capture("agent", "forge", {"tiles": ["A"]}, _snapshot(), "desc")
    second = registry.capture("agent", "forge", {"tiles": ["A"]}, _snapshot(), "desc")

    assert first == second
    assert len(registry.artifacts) == 1


def test_summon_merges_the_alignment_into_a_new_context(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))
    artifact_id = registry.capture(
        "forge_agent", "forge", {"tiles": ["A"]}, _snapshot(t=0.042, w=0.95, residual=0.003), "desc"
    )

    merged = registry.summon(artifact_id, {"tiles": [], "embeddings": []})

    assert merged["tiles"] == []
    assert merged["embeddings"] == []
    assert merged["_alignment"]["id"] == artifact_id
    assert merged["_calibrated_t"] == pytest.approx(0.042)
    assert merged["_calibrated_w"] == pytest.approx(0.95)
    assert merged["_residual"] == pytest.approx(0.003)


def test_summon_counts_each_summon(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))
    artifact_id = registry.capture("agent", "forge", {"tiles": ["A"]}, _snapshot(), "desc")

    registry.summon(artifact_id, {})
    registry.summon(artifact_id, {})

    assert registry.artifacts[artifact_id].summon_count == 2
    assert registry.list_alignments()[0]["summon_count"] == 2


def test_summon_of_an_unknown_artifact_returns_none(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))

    assert registry.summon("does-not-exist", {}) is None


def test_summon_reloads_an_artifact_from_disk(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))
    artifact_id = registry.capture(
        "forge_agent", "forge", {"tiles": ["A"]}, _snapshot(t=0.042, w=0.95, residual=0.003), "desc"
    )

    fresh = AlignmentRegistry(storage_path=str(tmp_path))
    merged = fresh.summon(artifact_id, {"tiles": []})

    assert merged is not None
    assert merged["_alignment"]["id"] == artifact_id
    assert merged["_alignment"]["agent"] == "forge_agent"
    assert merged["_alignment"]["room"] == "forge"
    assert merged["_calibrated_t"] == pytest.approx(0.042)
    assert merged["_residual"] == pytest.approx(0.003)


def test_list_alignments_filters_by_room_and_tag(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))
    registry.capture("a", "forge", {"x": 1}, _snapshot(), "forge constraint optimization")
    registry.capture("b", "crane-station", {"y": 2}, _snapshot(), "ESP32 crane timing")

    assert len(registry.list_alignments()) == 2
    assert [item["room"] for item in registry.list_alignments(room="forge")] == ["forge"]
    assert [item["room"] for item in registry.list_alignments(tag="ESP32")] == ["crane-station"]
    assert registry.list_alignments(room="nowhere") == []
    assert registry.list_alignments(tag="nothing-matches") == []


def test_list_alignments_sorts_by_summon_count_descending(tmp_path):
    registry = AlignmentRegistry(storage_path=str(tmp_path))
    first = registry.capture("a", "forge", {"x": 1}, _snapshot(), "first")
    second = registry.capture("b", "forge", {"y": 2}, _snapshot(), "second")

    registry.summon(first, {})
    registry.summon(first, {})
    registry.summon(second, {})

    assert [item["id"] for item in registry.list_alignments()] == [first, second]


def test_registry_creates_its_storage_directory(tmp_path):
    storage = tmp_path / "nested" / "store"

    registry = AlignmentRegistry(storage_path=str(storage))

    assert storage.is_dir()
    assert registry.path == str(storage)