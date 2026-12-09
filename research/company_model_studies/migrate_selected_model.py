"""Re-serialize the trusted Mac freeze with production inference class names."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

import joblib
from joblib.numpy_pickle import NumpyUnpickler, _validate_fileobject_and_memmap

from ai_ecosystem.company_scoring import model
from ai_ecosystem.company_scoring.integrity import production_manifest
from ai_ecosystem.company_scoring.score_company_sample import DEFAULT_FROZEN, SELECTED_MODEL, read_context
from ai_ecosystem.db.init_db import find_project_root
from ai_ecosystem.evidence.normalization import file_hash

SOURCE = Path("data/interim/calibration/company_model_experiments/company_ai_relevance_cleanup_v3/frozen") / SELECTED_MODEL
SOURCE_MARKER = "22e88a3eda6617c1d396e9b042be5158505e7b72835682d5623c6f2807939c83"
# The cleanup identity records this digest under dataset_manifest_file_hash.
CONTEXT_MANIFEST = "b5d2bec43dc57b87a28b88fdeaddf822ecba69d6bfc561809966c974e87e8e83"
CLASS_MAP = {
    ("ai_ecosystem.calibration.company_cleanup_features", "FrozenCompanyScorer"): model.FrozenCompanyScorer,
    ("ai_ecosystem.calibration.company_cleanup_features", "CleanGrounded"): model.CleanGrounded,
    ("ai_ecosystem.calibration.company_experiment_features", "ExperimentText"): model.FrozenText,
    ("ai_ecosystem.calibration.company_experiment_features", "NumericBlock"): model.NumericBlock,
}


class MacUnpickler(NumpyUnpickler):
    def find_class(self, module, name):
        if module.startswith("ai_ecosystem."):
            return CLASS_MAP[module, name]
        return super().find_class(module, name)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def migrate(source, destination, root):
    if destination.exists():
        raise FileExistsError(f"Destination already exists: {destination}")
    marker_bytes = (source / "complete.json").read_bytes()
    if hashlib.sha256(marker_bytes).hexdigest() != SOURCE_MARKER:
        raise ValueError("Source completion marker differs from the verified Mac freeze")
    marker = json.loads(marker_bytes)
    files = {}
    for filename, expected in marker["files"].items():
        contents = (source / filename).read_bytes()
        if hashlib.sha256(contents).hexdigest() != expected:
            raise ValueError(f"Original freeze checksum mismatch: {filename}")
        files[filename] = contents
    raw = files["model.joblib"]
    with _validate_fileobject_and_memmap(io.BytesIO(raw), "model.joblib") as (stream, _):
        bundle = MacUnpickler("model.joblib", stream, ensure_native_byte_order=True).load()
    if bundle.candidate != SELECTED_MODEL or set(bundle.names) != set(model.SELECTED_BLOCKS):
        raise ValueError("Unexpected frozen candidate or feature blocks")
    context_directory = root / bundle.provenance["config"]["dataset_directory"]
    if file_hash(context_directory / "manifest.json") != CONTEXT_MANIFEST:
        raise ValueError("Source overlap context differs from the frozen cleanup identity")
    _, config, _ = read_context(context_directory)
    if config != bundle.fitted["body"].config:
        raise ValueError("Frozen overlap configuration mismatch")

    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        output = Path(tmp) / SELECTED_MODEL
        output.mkdir()
        joblib.dump(bundle, output / "model.joblib", compress=3, protocol=4)
        loaded = joblib.load(output / "model.joblib")
        if type(loaded) is not model.FrozenCompanyScorer or loaded.provenance != bundle.provenance:
            raise ValueError("Migrated model failed reload or provenance check")
        # This is the original fit manifest. Migration changes serialization only.
        (output / "manifest.json").write_bytes(files["manifest.json"])
        record = {"source_revision": "mac-pipeline-verified-20261127",
                  "source_marker_sha256": SOURCE_MARKER, "source_files": marker["files"],
                  "model_sha256": file_hash(output / "model.joblib"),
                  "context_manifest_sha256": CONTEXT_MANIFEST,
                  "class_mapping": {f"{m}.{n}": f"{c.__module__}.{c.__name__}" for (m, n), c in CLASS_MAP.items()}}
        write_json(output / "migration.json", record)
        write_json(output / "complete.json", {"files": {p.name: file_hash(p) for p in sorted(output.iterdir())}})
        production_manifest(output)
        output.rename(destination)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = find_project_root()
    parser.add_argument("--source", type=Path, default=root / SOURCE)
    parser.add_argument("--destination", type=Path, default=root / DEFAULT_FROZEN / SELECTED_MODEL)
    args = parser.parse_args()
    if os.environ.get("PYTHONHASHSEED") != "0":
        parser.error("Use PYTHONHASHSEED=0 for reproducible serialization of frozen sets")
    print(json.dumps(migrate(args.source, args.destination, root), indent=2))


if __name__ == "__main__":
    main()
