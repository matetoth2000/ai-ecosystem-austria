"""Public installed-wheel checks. Build a tiny synthetic freeze using production inference classes."""
import argparse
import importlib.util
import importlib.resources
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import sysconfig
import unittest

import joblib
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from ai_ecosystem.company_scoring.model import CleanGrounded, FrozenCompanyScorer, FrozenText, NumericBlock
from ai_ecosystem.evidence.normalization import canonical, digest, file_hash
from ai_ecosystem.profiling.run_company_profile_batch import EXACT_CUTOFF

# Only this directory of public verification helpers is added to the isolated interpreter.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_runtime import CAL, MODEL, MODELS, MODULES, POLICY, fixture


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True))


def synthetic_reference(ref, tokenizer):
    relative = CAL / "company_modeling_datasets/company_ai_relevance_v1"
    # The registration command expects this conventional location for its 649-ID exclusion list.
    dataset = ref / relative
    dataset.mkdir(parents=True)
    config = {"extraction_version": "v1", "text": {"ngram_max": 1}, "lexicon": {"ai": ["machine"]},
              "aggregation": {"top_k": [3], "support_cap": 5},
              "overlap": {"substantive_words": 20, "generic_maximum_words": 20, "generic_markers": [],
                          "shingle_size": 5, "fingerprint_size": 10, "maximum_fingerprint_bucket": 100,
                          "jaccard": 0.9, "material_pages": 2, "smaller_site_fraction": 0.5}}
    tables = {"companies": pd.DataFrame({"bvd_id": [f"DEV{i}" for i in range(649)],
                                         "normalized_domain": ["dev.example"] * 649}),
              "websites": pd.DataFrame({"website_id": ["dev.example"]}),
              "pages": pd.DataFrame(columns=["final_host", "website_id", "content_id"]),
              "company_websites": pd.DataFrame(columns=["website_id", "bvd_id"]),
              "contents": pd.DataFrame(columns=["content_id"])}
    hashes = {}
    for name, table in tables.items():
        path = dataset / (name + ".parquet")
        table.to_parquet(path, index=False)
        hashes[name] = {"file_hash": file_hash(path)}
    write_json(dataset / "config_snapshot.json", config)
    write_json(dataset / "manifest.json", {"config_hash": digest(canonical(config)), "tables": hashes})
    text = FrozenText()
    text.vocabulary, text.idf, text.config = {"machine": 0}, np.ones(1), config
    grounded = CleanGrounded()
    grounded.aliases = [["machine learning"]]
    fitted = {"body": text, "titles": text, "G3": grounded}
    names = {"body_mean": ["machine"], "titles_mean": ["machine"], "G3": ["machine learning"]}
    for block, column in [("N", "availability_usable"), ("L2", "lex2_band_explicit_ai_presence")]:
        processor = NumericBlock()
        processor.columns = [column]
        processor.imputer = SimpleImputer().fit(pd.DataFrame({column: [0., 1.]}))
        processor.keep = np.array([True])
        processor.scaler = StandardScaler().fit([[0.], [1.]])
        fitted[block], names[block] = processor, [column]
    classifier = LogisticRegression().fit([[-1.] * 5, [0.] * 5], [0, 1])
    lexicon = {"categories": {"machine": {"band": "explicit_ai", "aliases": ["machine learning"]}},
               "acronyms": [], "context_terms": []}
    provenance = {"lexicon": lexicon, "config": {"support_cap": 5, "dataset_directory": str(relative)}}
    bundle = FrozenCompanyScorer(classifier, MODEL, fitted, names, provenance)
    model = ref / MODELS / MODEL
    model.mkdir(parents=True)
    joblib.dump(bundle, model / "model.joblib")
    write_json(model / "manifest.json", {"fixture": True})
    write_json(model / "migration.json", {"model_sha256": file_hash(model / "model.joblib"),
                                         "context_manifest_sha256": file_hash(dataset / "manifest.json")})
    write_json(model / "complete.json", {"files": {p.name: file_hash(p) for p in model.iterdir()}})
    write_json(ref / POLICY, {"model": MODEL, "score_rule": "score >= cutoff; include all ties",
                              "policies": [{"budget_usd": 200, "cutoff": str(EXACT_CUTOFF)}]})
    (ref / ".cache").mkdir()
    (ref / ".cache/tiktoken").symlink_to(tokenizer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    work = Path.cwd()
    if sys.flags.optimize or {name for _, name in socket.if_nameindex()} != {"lo"} or os.getuid() == 0:
        parser.error("Use an unprivileged process with network isolated and assertions enabled")
    assert not importlib.util.find_spec("research")
    assert not importlib.util.find_spec("ai_ecosystem.calibration")
    prompt_dir = importlib.resources.files("ai_ecosystem.profiling").joinpath("prompts")
    assert prompt_dir.joinpath("company_ai_profile_v4.txt").read_text().strip()
    assert json.loads(prompt_dir.joinpath("company_ai_profile_v4.schema.json").read_bytes())
    for module in MODULES:
        assert Path(importlib.util.find_spec(module).origin).resolve().is_relative_to(Path(sys.prefix).resolve())
    tests = work / "tests"
    shutil.copytree(args.tests, tests)
    config = Path(sysconfig.get_path("data")) / "share/ai-ecosystem/config"
    shutil.copytree(config, work / "config")
    schema = work / "src/ai_ecosystem/db/schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_bytes(importlib.resources.files("ai_ecosystem.db").joinpath("schema.sql").read_bytes())
    # Several historical test fixtures use checkout-relative paths for these two resources.
    os.environ["AI_ECOSYSTEM_ROOT"] = str(work)
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.discover(str(tests)))
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(1)
    ref = work / "synthetic"
    synthetic_reference(ref, args.cache)
    fixture(work, ref)


if __name__ == "__main__":
    main()
