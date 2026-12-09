"""Verify the frozen bundle before loading fitted parameters."""
import json
from pathlib import Path

from ai_ecosystem.evidence.normalization import file_hash


def valid_checkpoint(directory):
    directory = Path(directory)
    marker = directory / "complete.json"
    if not marker.is_file():
        return None
    result = json.loads(marker.read_text(encoding="utf-8"))
    for name, expected in result["files"].items():
        path = directory / name
        if not path.resolve().is_relative_to(directory.resolve()) or not path.is_file() or file_hash(path) != expected:
            raise ValueError(f"Corrupt checkpoint: {path}")
    return result


def production_manifest(directory):
    marker = valid_checkpoint(directory)
    required = {"model.joblib", "manifest.json", "migration.json"}
    if marker is None or required != set(marker["files"]):
        raise ValueError(f"Incomplete frozen model: {directory}. Use the migrated production bundle.")
    migration = json.loads((directory / "migration.json").read_text(encoding="utf-8"))
    if migration["model_sha256"] != marker["files"]["model.joblib"]:
        raise ValueError("Migrated model checksum mismatch")
    return migration
