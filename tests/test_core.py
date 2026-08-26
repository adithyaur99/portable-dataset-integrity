from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import dataset_integrity.core as core
from dataset_integrity import (
    MANIFEST_NAME,
    MARKER_NAME,
    DatasetIntegrityError,
    build_manifest,
    generate_fixture,
    publish_dataset,
    validate_dataset,
)


def test_publish_and_validate_round_trip(tmp_path: Path) -> None:
    source = generate_fixture(tmp_path / "source", file_count=4, bytes_per_file=64, seed=7)
    target = tmp_path / "published"

    published = publish_dataset(source, target, dataset_id="camera-fixtures", version="v1")
    validated = validate_dataset(target)

    assert validated == published
    assert validated.file_count == 4
    assert validated.total_bytes == 256
    assert (target / MANIFEST_NAME).is_file()
    assert (target / MARKER_NAME).is_file()


def test_manifest_is_stable_for_identical_content(tmp_path: Path) -> None:
    first = generate_fixture(tmp_path / "first", file_count=3, bytes_per_file=32, seed=11)
    second = generate_fixture(tmp_path / "second", file_count=3, bytes_per_file=32, seed=11)

    assert build_manifest(first, dataset_id="demo", version="v1") == build_manifest(
        second,
        dataset_id="demo",
        version="v1",
    )


def test_repeat_publish_is_idempotent(tmp_path: Path) -> None:
    source = generate_fixture(tmp_path / "source", file_count=2, bytes_per_file=20)
    target = tmp_path / "published"

    first = publish_dataset(source, target, dataset_id="demo", version="v1")
    marker_before = (target / MARKER_NAME).read_bytes()
    second = publish_dataset(source, target, dataset_id="demo", version="v1")

    assert second == first
    assert (target / MARKER_NAME).read_bytes() == marker_before


def test_tampered_file_is_detected(tmp_path: Path) -> None:
    source = generate_fixture(tmp_path / "source", file_count=1, bytes_per_file=16)
    target = tmp_path / "published"
    publish_dataset(source, target, dataset_id="demo", version="v1")

    published_file = next((target / "data").rglob("*.bin"))
    published_file.write_bytes(b"tampered-content")

    with pytest.raises(DatasetIntegrityError, match="size mismatch|sha256 mismatch"):
        validate_dataset(target)


def test_missing_completion_marker_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "partial"
    target.mkdir()
    (target / MANIFEST_NAME).write_text("{}")

    with pytest.raises(DatasetIntegrityError, match=MARKER_NAME):
        validate_dataset(target)


def test_manifest_digest_mismatch_is_detected(tmp_path: Path) -> None:
    source = generate_fixture(tmp_path / "source", file_count=1, bytes_per_file=16)
    target = tmp_path / "published"
    publish_dataset(source, target, dataset_id="demo", version="v1")

    manifest_path = target / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text())
    manifest["version"] = "changed"
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(DatasetIntegrityError, match="manifest digest"):
        validate_dataset(target)


def test_symbolic_link_source_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    (source / "linked.bin").symlink_to(outside)

    with pytest.raises(DatasetIntegrityError, match="symbolic links"):
        build_manifest(source, dataset_id="demo", version="v1")


def test_existing_different_target_is_not_overwritten(tmp_path: Path) -> None:
    first = generate_fixture(tmp_path / "first", file_count=1, bytes_per_file=16, seed=1)
    second = generate_fixture(tmp_path / "second", file_count=1, bytes_per_file=16, seed=2)
    target = tmp_path / "published"
    publish_dataset(first, target, dataset_id="demo", version="v1")

    with pytest.raises(DatasetIntegrityError, match="different dataset"):
        publish_dataset(second, target, dataset_id="demo", version="v1")


def test_completion_marker_is_written_last(tmp_path: Path, monkeypatch) -> None:
    source = generate_fixture(tmp_path / "source", file_count=1, bytes_per_file=16)
    writes: list[str] = []
    real_write = core._write_json

    def recording_write(path: Path, payload: dict) -> None:
        writes.append(path.name)
        real_write(path, payload)

    monkeypatch.setattr(core, "_write_json", recording_write)
    publish_dataset(source, tmp_path / "published", dataset_id="demo", version="v1")

    assert writes == [MANIFEST_NAME, MARKER_NAME]


def test_cross_platform_backslash_path_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "..\\escape.bin").write_bytes(b"unsafe-on-windows")

    with pytest.raises(DatasetIntegrityError, match="unsafe relative path"):
        build_manifest(source, dataset_id="demo", version="v1")


def test_symlinked_published_directory_is_rejected(tmp_path: Path) -> None:
    source = generate_fixture(tmp_path / "source", file_count=1, bytes_per_file=16)
    target = tmp_path / "published"
    publish_dataset(source, target, dataset_id="demo", version="v1")

    group = next((target / "data").iterdir())
    outside = tmp_path / "outside"
    shutil.copytree(group, outside)
    shutil.rmtree(group)
    group.symlink_to(outside, target_is_directory=True)

    with pytest.raises(DatasetIntegrityError, match="unsafe dataset file"):
        validate_dataset(target)
