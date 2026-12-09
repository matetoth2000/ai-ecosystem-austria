"""Offline acceptance checks for the installed production wheel and private Mac trial inputs."""
import argparse
from collections import Counter
import contextlib
import csv
import hashlib
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import sysconfig
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frozen_scores import TRIAL_SELECTED_ATOL, compare_scores, read_rows

MODULES = tuple("ai_ecosystem." + name for name in (
    "registration.build_acquisition_pool", "discovery.homepage_discovery",
    "acquisition.run_acquisition", "extraction.run_extraction",
    "company_scoring.score_company_sample", "profiling.run_company_profile_batch",
))
REGISTER, DISCOVER, ACQUIRE, EXTRACT, SCORE, PROFILE = MODULES
SAMPLE = "fresh_acquisition_trial_20261119_v1"
MODEL = "cleaned_grounded_combined"
CAL = Path("data/interim/calibration")
MODELS = Path("data/interim/production_models")
POLICY = CAL / "company_score_analysis/independent_validation_holdout_v1/policy_freeze.json"


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def command(module, *args):
    if module not in MODULES:
        raise ValueError(module)
    return [sys.executable, "-I", "-B", "-m", module, *map(str, args)]


def cli(module, *args):
    subprocess.run(command(module, *args), check=True, stdout=subprocess.DEVNULL)


def mocked_cli(module, *args):
    with patch.object(sys, "argv", command(module, *args)[4:]), contextlib.redirect_stdout(io.StringIO()):
        importlib.import_module(module).main()


def setup_root(root, reference):
    root.mkdir()
    shutil.copytree(Path(sysconfig.get_path("data")) / "share/ai-ecosystem/config", root / "config")
    (root / "db").mkdir()
    for rel in (MODELS, CAL / "company_modeling_datasets", POLICY):
        destination = root / rel
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.symlink_to(reference / rel)
    os.environ["AI_ECOSYSTEM_ROOT"] = str(root)
    os.environ["TIKTOKEN_CACHE_DIR"] = str(reference / ".cache/tiktoken")


def batch_client(raw_result):
    client = Mock()
    client.batches.list.return_value = SimpleNamespace(data=[], has_more=False)
    client.files.create.return_value = {"id": "fixture-upload"}
    batch = {"id": "fixture-batch", "status": "completed", "output_file_id": "fixture-output"}

    def submit(**kwargs):
        batch.update(input_file_id=kwargs["input_file_id"], metadata=kwargs["metadata"])
        return batch

    client.batches.create.side_effect = submit
    client.batches.retrieve.return_value = batch
    client.files.content.return_value = SimpleNamespace(text=raw_result)
    return client


def prepare_args(sample, scores):
    return ["prepare", "--sample-id", sample, "--scores", scores, "--spend-allowance-usd", "2",
            "--queue-allowance-tokens", "1000000000"]


def fixture(work, reference):
    import requests
    from ai_ecosystem.db.init_db import init_database
    from ai_ecosystem.profiling import batch_engine

    root = work / "fixture"
    setup_root(root, reference)
    for module in MODULES:
        cli(module, "--help")
    with sqlite3.connect(init_database(root)) as db:
        for i in range(102):
            domain = f"stage{i}.at"
            db.execute("INSERT INTO domains(domain,firm_count,is_excluded) VALUES (?,1,0)", (domain,))
            db.execute("INSERT INTO firms(bvd_id,firm_name,normalized_domain,nace_code) VALUES (?,?,?,?)",
                       (f"TEST{i:04}", f"Stage {i}", domain, "J620"))
    sample = "mock100"
    cli(REGISTER, "trial", "--sample-id", sample, "--seed", 20261119)
    html = b"""<html lang="en"><title>Artificial Intelligence and Machine Learning Solutions</title>
    <a href="/products/machine-learning">Machine learning products</a><main>
    <h1>Computer Vision and Artificial Intelligence Solutions</h1>
    <p>Our team develops machine learning models and artificial intelligence products. We build computer
    vision systems, train neural networks, and deliver AI services to our customers. Our own AI platform
    combines natural language processing and machine learning with data engineering.</p>
    <p>We develop deep learning software for industrial robotics. Our computer vision engineers design
    and deploy intelligent inspection systems and fine-tune large language models. Our machine learning
    products help customers identify defects in production.</p></main></html>"""

    def fetch(session, method, url, **kwargs):
        response = requests.Response()
        response.url = url
        response.status_code = 404 if "robots.txt" in url or ".xml" in url else 200
        response._content = html if response.status_code == 200 else b""
        response.encoding = "utf-8"
        response.headers["Content-Type"] = "text/html"
        return response

    with patch.object(requests.sessions.Session, "request", new=fetch):
        mocked_cli(DISCOVER, "--sample-id", sample, "--limit", 1, "--max-workers", 1)
        mocked_cli(ACQUIRE, "--sample-id", sample, "--fetch-scope", "discovered", "--max-workers", 1)
    cli(EXTRACT, "--sample-id", sample)
    scores = root / "scores.csv"
    cli(SCORE, "--sample-id", sample, "--output", scores)
    assert Counter(row["state"] for row in rows(scores)) == {"PROCESSABLE": 1, "NO_EVIDENCE": 99}
    run = root / "run"
    cli(PROFILE, "--run-dir", run, *prepare_args(sample, scores))
    with patch.object(batch_engine, "client_for", return_value=batch_client("")):
        for args in (("submit", "--confirm-paid"), ("status",), ("ingest",)):
            mocked_cli(PROFILE, "--run-dir", run, *args)
    cli(PROFILE, "--run-dir", run, "report")
    assert read(run / "report.json")["status_counts"] == {"missing": 1, "not_selected": 99}
    print("All six installed commands passed on the 100-company fixture.", flush=True)


def replay(work, reference):
    from ai_ecosystem.profiling import batch_engine
    root = work / "trial"
    setup_root(root, reference)
    baseline = reference / "baseline"
    shutil.copyfile(reference / "replay.sqlite", root / "db/ai_ecosystem.sqlite")
    evidence = root / "data/extracted"
    evidence.symlink_to(reference / "data/extracted")
    scores = root / "scores.csv"
    cli(SCORE, "--sample-id", SAMPLE, "--output", scores)
    original, actual = read_rows(baseline / "input_scores.csv"), read_rows(scores)
    assert original and actual
    assert list(actual[0]) == [k for k in original[0] if k != "reference_logistic_size"]
    for row in original:
        del row["reference_logistic_size"]
    from ai_ecosystem.profiling.run_company_profile_batch import EXACT_CUTOFF
    parity = compare_scores(original, actual, MODEL, total=100, scored=63,
                            atol=TRIAL_SELECTED_ATOL, cutoff=EXACT_CUTOFF)
    print("Frozen trial score acceptance:", parity, flush=True)
    run = root / "prepared"
    prep = prepare_args(SAMPLE, scores)
    cli(PROFILE, "--run-dir", run, *prep)
    cli(PROFILE, "--run-dir", run, *prep, "--resume")

    def selection(directory):
        manifest = map(json.loads, (directory / "company_manifest.jsonl").read_text().splitlines())
        return [r["company_id"] for r in manifest if r["selected"]]

    selected = selection(run)
    print("Selection changed:", selected != selection(baseline), "Linux IDs:", selected, flush=True)
    assert len(selected) == 5 and selected == selection(baseline)
    name = "batch_0001.jsonl"
    content = (run / name).read_bytes()
    assert content == (baseline / name).read_bytes()
    print("Request JSONL SHA-256:", hashlib.sha256(content).hexdigest(), flush=True)
    raw = (baseline / "raw_results" / (name + ".output.jsonl")).read_text()
    client = batch_client(raw)
    with patch.object(batch_engine, "client_for", return_value=client):
        mocked_cli(PROFILE, "--run-dir", run, "submit", "--confirm-paid")
        submitted = work / "submitted"
        shutil.copytree(run, submitted)
        mocked_cli(PROFILE, "--run-dir", run, "ingest")
    cli(PROFILE, "--run-dir", run, "report")
    assert read(run / "report.json")["valid_labels"] == {"KEEP": 2, "EXCLUDE": 3}
    previous = work / "original-reports"
    run.rename(previous)
    run = previous
    cli(PROFILE, "--run-dir", submitted, *prep, "--resume")
    # Change the evidence root while preserving every input file byte.
    alternate = work / "relocated-data"
    setup_root(alternate, reference)
    (alternate / "data/extracted").symlink_to(reference / "data/extracted")
    shutil.copyfile(root / "db/ai_ecosystem.sqlite", alternate / "db/ai_ecosystem.sqlite")
    result = subprocess.run(command(PROFILE, "--run-dir", submitted, *prep, "--resume"), capture_output=True)
    assert result.returncode and b"Resume identity/source mismatch" in result.stderr
    (alternate / "data/extracted").unlink()
    evidence.unlink()
    cli(PROFILE, "--run-dir", submitted, "dry-run")
    with patch.object(batch_engine, "client_for", return_value=client):
        mocked_cli(PROFILE, "--run-dir", submitted, "status")
        mocked_cli(PROFILE, "--run-dir", submitted, "ingest")
    cli(PROFILE, "--run-dir", submitted, "report")
    for n in ("report.md", "report.json", "company_results.csv"):
        assert (submitted / n).read_bytes() == (run / n).read_bytes(), n
    report = read(run / "report.json")
    print("Relocated reports byte-identical; stored Batch path:", report["preparation"]["files"][0]["path"])
    print("Saved ingestion:", report["valid_labels"], "unresolved:", report["unresolved_selected"])
    prior = read(baseline / "report.json")
    changed = [key for key in report if report[key] != prior[key]]
    prep_changes = [key for key in report["preparation"] if report["preparation"][key] != prior["preparation"][key]]
    row_changes = Counter(key for old, new in zip(prior["company_results"], report["company_results"], strict=True)
                          for key in new if old[key] != new[key])
    print("Linux versus Mac report:", changed, "preparation fields:", prep_changes,
          "company fields and counts:", dict(row_changes))
    print("Matching Mac report bytes:", [n for n in ("company_results.csv", "report.md", "report.json")
                                         if (baseline / n).read_bytes() == (run / n).read_bytes()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    ref, work = args.reference.resolve(), args.work.resolve()
    if sys.platform != "linux" or os.geteuid() == 0 or sys.flags.optimize:
        parser.error("Use an unprivileged Linux process with assertions enabled")
    interfaces = {name for _, name in socket.if_nameindex()}
    readonly = bool(os.statvfs(ref).f_flag & os.ST_RDONLY)
    if interfaces != {"lo"} or not readonly:
        parser.error(f"Expected loopback only and a read-only reference mount, got {interfaces=} {readonly=}")
    if importlib.util.find_spec("research") or importlib.util.find_spec("ai_ecosystem.calibration"):
        parser.error("The environment contains research modules")
    for module in MODULES:
        assert Path(importlib.util.find_spec(module).origin).resolve().is_relative_to(Path(sys.prefix).resolve())
    work.mkdir(exist_ok=False)
    os.chdir(work)
    fixture(work, ref)
    replay(work, ref)


if __name__ == "__main__":
    main()
