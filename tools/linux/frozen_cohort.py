"""Private 649-company reference check. Run each mode in a separate Python process."""
import argparse
import hashlib
from pathlib import Path
import sys

import joblib
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frozen_scores import COHORT_REFERENCE_ATOL, COHORT_SELECTED_ATOL, compare_scores, read_rows

SELECTED = "cleaned_grounded_combined"
ORIGINALS = {"reference_logistic_size": "e4f4abb57e8f597aebf8449193e7a8669c6ebaa91f19efc2bf2e682d1129b125",
             SELECTED: "a4ffdbd82b373f94df3f167799dc9f4da00d4f00dd137697633580c0629fbe43"}
MIGRATED_SHA256 = "42a2f7507fbb15c5c38f2c21712b95879b1646d2e801bd1af89dc486701cc176"


def trusted_model(directory, expected):
    path = directory / "model.joblib"
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected frozen model checksum: {path}")
    return joblib.load(path)


def historic(args):
    sys.path.insert(0, str(args.tag_src.resolve()))
    from ai_ecosystem.calibration.company_tuning_contract import load_full_cohort, valid_checkpoint
    from ai_ecosystem.calibration.company_tuning_features import expanded_lexical, document_maps

    if not valid_checkpoint(args.original):
        raise ValueError("Missing historical freeze completion marker")
    models = {name: trusted_model(args.original / name, sha) for name, sha in ORIGINALS.items()}
    _, frame, numeric = load_full_cohort(args.dataset)
    ids = frame.bvd_id.to_list()
    if len(set(ids)) != 649 or len(ids) != 649:
        raise ValueError("Unexpected frozen cohort")
    info = models[SELECTED].provenance
    lexical, _ = expanded_lexical(args.dataset, frame, info["lexicon"], info["config"])
    docs = {channel: block.documents for channel, block in document_maps(args.dataset).items()}
    inputs = (ids, docs, numeric, lexical, frame.set_index("bvd_id").state)
    args.output.mkdir(parents=True, exist_ok=False)
    joblib.dump(inputs, args.output / "inputs.joblib", compress=1)
    for name, model in models.items():
        model.score(*inputs).to_csv(args.output / (name + ".csv"), index=False)


def migrated(args):
    from ai_ecosystem.company_scoring.integrity import production_manifest
    production_manifest(args.model)
    model = trusted_model(args.model, MIGRATED_SHA256)
    # This file must be the trusted output of the historical process above.
    result = model.score(*joblib.load(args.output / "inputs.joblib"))
    old = pd.read_csv(args.output / (SELECTED + ".csv"), float_precision="round_trip")
    pd.testing.assert_frame_equal(old, result, check_exact=True)
    result.to_csv(args.output / "migrated.csv", mode="x", index=False)


def compare(args):
    from ai_ecosystem.profiling.run_company_profile_batch import EXACT_CUTOFF
    mac, linux = ({name: read_rows(directory / (name + ".csv"))
                   for name in (*ORIGINALS, "migrated")}
                  for directory in (args.mac, args.linux))
    for label, platform in (("Mac", mac), ("Linux", linux)):
        if platform[SELECTED] != platform["migrated"]:
            raise ValueError(f"{label} same-platform migration differs")

    for name in (*ORIGINALS, "migrated"):
        reference = name == "reference_logistic_size"
        result = compare_scores(mac[name], linux[name], "score", total=649, scored=476,
                                atol=COHORT_REFERENCE_ATOL if reference else COHORT_SELECTED_ATOL,
                                cutoff=None if reference else EXACT_CUTOFF, check_zero=True)
        print(name, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for command, options in [(historic, ["tag-src", "dataset", "original", "output"]),
                             (migrated, ["model", "output"]), (compare, ["mac", "linux"])]:
        sub = modes.add_parser(command.__name__)
        for option in options:
            sub.add_argument("--" + option, type=Path, required=True)
        sub.set_defaults(function=command)
    args = parser.parse_args()
    args.function(args)
