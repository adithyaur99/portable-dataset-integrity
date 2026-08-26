"""Deterministic publication and validation for small file-based datasets."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

MANIFEST_NAME = "manifest.json"
MARKER_NAME = "_PUBLISHED.json"
MANIFEST_SCHEMA = "portable-dataset-integrity/manifest/v1"
MARKER_SCHEMA = "portable-dataset-integrity/published/v1"
COPY_CHUNK_BYTES = 1024 * 1024


class DatasetIntegrityError(RuntimeError):
    """Raised when a dataset cannot be safely published or validated."""


@dataclass(frozen=True)
class ValidationReport:
    dataset_id: str
    version: str
    manifest_sha256: str
    file_count: int
    total_bytes: int

    def to_dict(self) -> dict[str, str | int | bool]:
        return {
            "valid": True,
            "dataset_id": self.dataset_id,
            "version": self.version,
            "manifest_sha256": self.manifest_sha256,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
        }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(COPY_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_bytes(_canonical_json_bytes(payload))


def _safe_relative_path(path: str) -> PurePosixPath:
    candidate = PurePosixPath(path)
    if (
        "\\" in path
        or candidate.is_absolute()
        or not candidate.parts
        or any(part in {"", ".", ".."} for part in candidate.parts)
        or candidate.as_posix() != path
    ):
        raise DatasetIntegrityError(f"unsafe relative path: {path!r}")
    return candidate


def _source_files(source: Path) -> list[Path]:
    if not source.is_dir():
        raise DatasetIntegrityError(f"source is not a directory: {source}")

    files: list[Path] = []
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise DatasetIntegrityError(f"symbolic links are not allowed: {path}")
        if path.is_file():
            files.append(path)
    if not files:
        raise DatasetIntegrityError("source dataset contains no files")
    return files


def build_manifest(source: str | Path, *, dataset_id: str, version: str) -> dict[str, Any]:
    """Create a deterministic manifest without modifying the source."""

    source_path = Path(source).resolve()
    if not dataset_id.strip() or not version.strip():
        raise DatasetIntegrityError("dataset_id and version must not be empty")

    entries: list[dict[str, str | int]] = []
    for path in _source_files(source_path):
        relative = path.relative_to(source_path).as_posix()
        _safe_relative_path(relative)
        entries.append(
            {
                "path": relative,
                "size_bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
        )

    return {
        "schema": MANIFEST_SCHEMA,
        "dataset_id": dataset_id,
        "version": version,
        "file_count": len(entries),
        "total_bytes": sum(int(entry["size_bytes"]) for entry in entries),
        "files": entries,
    }


def _marker_for(manifest: dict[str, Any]) -> dict[str, Any]:
    manifest_sha256 = hashlib.sha256(_canonical_json_bytes(manifest)).hexdigest()
    return {
        "schema": MARKER_SCHEMA,
        "manifest": MANIFEST_NAME,
        "manifest_sha256": manifest_sha256,
        "file_count": manifest["file_count"],
        "total_bytes": manifest["total_bytes"],
    }


def publish_dataset(
    source: str | Path,
    target: str | Path,
    *,
    dataset_id: str,
    version: str,
) -> ValidationReport:
    """Publish a dataset atomically, writing the completion marker last."""

    source_path = Path(source).resolve()
    target_path = Path(target).resolve()
    if target_path == source_path or source_path in target_path.parents:
        raise DatasetIntegrityError("target must not be inside the source dataset")

    manifest = build_manifest(source_path, dataset_id=dataset_id, version=version)
    marker = _marker_for(manifest)

    if target_path.exists():
        existing = validate_dataset(target_path)
        if existing.manifest_sha256 == marker["manifest_sha256"]:
            return existing
        raise DatasetIntegrityError(f"target already contains a different dataset: {target_path}")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{target_path.name}.publishing-", dir=target_path.parent)
    )
    try:
        data_root = temporary / "data"
        for entry in manifest["files"]:
            relative = _safe_relative_path(str(entry["path"]))
            source_file = source_path.joinpath(*relative.parts)
            destination = data_root.joinpath(*relative.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_file, destination)

        _write_json(temporary / MANIFEST_NAME, manifest)
        _write_json(temporary / MARKER_NAME, marker)
        os.replace(temporary, target_path)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    return validate_dataset(target_path)


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise DatasetIntegrityError(f"missing required file: {path.name}") from error
    except json.JSONDecodeError as error:
        raise DatasetIntegrityError(f"invalid JSON in {path.name}: {error}") from error
    if not isinstance(payload, dict):
        raise DatasetIntegrityError(f"{path.name} must contain a JSON object")
    return payload


def validate_dataset(target: str | Path) -> ValidationReport:
    """Validate marker, manifest, paths, sizes, and every file digest."""

    target_path = Path(target).resolve()
    marker = _load_json(target_path / MARKER_NAME)
    manifest = _load_json(target_path / MANIFEST_NAME)

    if marker.get("schema") != MARKER_SCHEMA:
        raise DatasetIntegrityError("unsupported publication marker schema")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise DatasetIntegrityError("unsupported manifest schema")
    if not isinstance(manifest.get("dataset_id"), str) or not manifest["dataset_id"].strip():
        raise DatasetIntegrityError("manifest dataset_id must be a non-empty string")
    if not isinstance(manifest.get("version"), str) or not manifest["version"].strip():
        raise DatasetIntegrityError("manifest version must be a non-empty string")

    manifest_sha256 = hashlib.sha256(_canonical_json_bytes(manifest)).hexdigest()
    if marker.get("manifest_sha256") != manifest_sha256:
        raise DatasetIntegrityError("manifest digest does not match the publication marker")

    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise DatasetIntegrityError("manifest files must be a non-empty list")

    seen: set[str] = set()
    total_bytes = 0
    data_root = target_path / "data"
    for entry in entries:
        if not isinstance(entry, dict):
            raise DatasetIntegrityError("each manifest file entry must be an object")
        relative = _safe_relative_path(str(entry.get("path", "")))
        relative_text = relative.as_posix()
        if relative_text in seen:
            raise DatasetIntegrityError(f"duplicate manifest path: {relative_text}")
        seen.add(relative_text)

        if not isinstance(entry.get("size_bytes"), int) or entry["size_bytes"] < 0:
            raise DatasetIntegrityError(f"invalid size for {relative_text}")
        declared_digest = entry.get("sha256")
        if (
            not isinstance(declared_digest, str)
            or len(declared_digest) != 64
            or any(character not in "0123456789abcdef" for character in declared_digest)
        ):
            raise DatasetIntegrityError(f"invalid sha256 for {relative_text}")

        file_path = data_root
        unsafe_component = False
        for part in relative.parts:
            file_path /= part
            unsafe_component = unsafe_component or file_path.is_symlink()
        if unsafe_component or not file_path.is_file():
            raise DatasetIntegrityError(f"missing or unsafe dataset file: {relative_text}")
        actual_size = file_path.stat().st_size
        if entry.get("size_bytes") != actual_size:
            raise DatasetIntegrityError(f"size mismatch for {relative_text}")
        if entry.get("sha256") != _sha256_file(file_path):
            raise DatasetIntegrityError(f"sha256 mismatch for {relative_text}")
        total_bytes += actual_size

    if manifest.get("file_count") != len(entries) or marker.get("file_count") != len(entries):
        raise DatasetIntegrityError("file count does not match manifest and marker")
    if manifest.get("total_bytes") != total_bytes or marker.get("total_bytes") != total_bytes:
        raise DatasetIntegrityError("total byte count does not match manifest and marker")

    return ValidationReport(
        dataset_id=str(manifest.get("dataset_id", "")),
        version=str(manifest.get("version", "")),
        manifest_sha256=manifest_sha256,
        file_count=len(entries),
        total_bytes=total_bytes,
    )


def generate_fixture(
    output: str | Path,
    *,
    file_count: int = 6,
    bytes_per_file: int = 2048,
    seed: int = 42,
) -> Path:
    """Generate a deterministic nested binary dataset for the experiment."""

    if file_count < 1 or bytes_per_file < 1:
        raise DatasetIntegrityError("file_count and bytes_per_file must be positive")
    output_path = Path(output).resolve()
    if output_path.exists():
        if not output_path.is_dir():
            raise DatasetIntegrityError(f"fixture output is not a directory: {output_path}")
        if any(output_path.iterdir()):
            raise DatasetIntegrityError(f"fixture output is not empty: {output_path}")
    output_path.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    for index in range(file_count):
        group = output_path / f"group-{index % 2:02d}"
        group.mkdir(parents=True, exist_ok=True)
        (group / f"sample-{index:03d}.bin").write_bytes(rng.randbytes(bytes_per_file))
    return output_path
