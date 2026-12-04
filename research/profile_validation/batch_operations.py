"""Safeguards and result handling for the frozen selection/holdout study."""
from collections import Counter
import json
from pathlib import Path

from ai_ecosystem.evidence.normalization import file_hash
from ai_ecosystem.profiling import batch_engine as engine
from ai_ecosystem.profiling.batch_engine import read_jsonl
from ai_ecosystem.profiling.batch_files import MAX_FILE_BYTES, MAX_REQUESTS, atomic_json
from ai_ecosystem.profiling.contract import digest, request_body

QUEUE_ALLOWANCE = 1_000_000_000  # User-confirmed for the 2026-10-20 study.


def validate_run(directory: Path) -> tuple[dict, dict[str, dict], dict[str, dict]]:
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    identity = json.loads((directory / "preparation_identity.json").read_text(encoding="utf-8"))
    if (summary["included"], summary["quarantined"], summary["skipped_no_usable_package"],
            summary["no_evidence"], summary["unresolved"], summary["reviewed_inclusions"]) != (1081, 2, 1, 416, 0, 64):
        raise ValueError("Not the finalized 1,081-request run")
    if summary["submission_blocked"]:
        raise ValueError("Preparation is blocked from submission")
    if (summary["contract_id"], summary["mapping_version"], summary["quote_validation_version"]) != (
            "company_ai_profile_v4", "company_ai_profile_mapping_v4", "quote_edge_whitespace_v2"):
        raise ValueError("Approved contract changed")
    config = json.loads((directory / "config_snapshot.json").read_text(encoding="utf-8"))
    schema = json.loads((directory / "schema_snapshot.json").read_text(encoding="utf-8"))
    prompt = (directory / "prompt_snapshot.txt").read_text(encoding="utf-8")
    if (config["model"], config["reasoning_effort"], config["website_evidence_token_cap"],
            config["max_output_tokens"]) != ("gpt-6-luna", "low", 250000, 8000):
        raise ValueError("Approved request settings changed")
    if digest(schema) != identity["schema_sha256"]:
        raise ValueError("Schema snapshot changed")
    import hashlib
    if hashlib.sha256(prompt.encode("utf-8")).hexdigest() != identity["prompt_sha256"]:
        raise ValueError("Prompt snapshot changed")
    manifest = {row["company_id"]: row for row in read_jsonl(directory / "company_manifest.jsonl")}
    if len(manifest) != 1084 or Counter(row["status"] for row in manifest.values()) != {
            "included": 1081, "quarantined": 2, "skipped_no_usable_package": 1}:
        raise ValueError("Final company manifest changed")
    records = {}
    for path in sorted((directory / "work").glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        cid = record["company_id"]
        line = record["batch_line"]
        body = line["body"]
        if len(body.get("input", [])) != 2:
            raise ValueError(f"Invalid model input messages: {cid}")
        visible = json.loads(body["input"][1]["content"])
        if (cid in records or record["identity_hash"] != digest(identity)
                or digest(line["body"]) != record["request_hash"]
                or visible.get("company_id") != cid or not visible.get("pages")
                or body != request_body(visible, config, prompt, schema)
                or manifest[cid]["status"] != "included"
                or manifest[cid]["split"] != record["split"]
                or line["custom_id"] != f"independent-v1-{cid}-{record['request_hash'][:16]}"
                or line["method"] != "POST" or line["url"] != "/v1/responses"
                or line["body"]["model"] != config["model"]
                or line["body"]["reasoning"] != {"effort": "low"}
                or line["body"]["max_output_tokens"] != 8000):
            raise ValueError(f"Invalid request checkpoint: {path}")
        records[cid] = record
    if len(records) != 1081 or set(records) != {cid for cid, row in manifest.items() if row["status"] == "included"}:
        raise ValueError("Incomplete request checkpoints")
    files = {Path(item["path"]).name: item for item in summary["files"]}
    if len(files) != len(summary["files"]):
        raise ValueError("Duplicate Batch file names")
    seen = set()
    total_tokens = 0
    for name, item in files.items():
        path = directory / name
        if (file_hash(path) != item["sha256"] or path.stat().st_size != item["bytes"]
                or item["bytes"] > MAX_FILE_BYTES or item["requests"] > MAX_REQUESTS):
            raise ValueError(f"Batch file changed or exceeds limits: {name}")
        lines = read_jsonl(path)
        if len(lines) != item["requests"]:
            raise ValueError(f"Batch line count changed: {name}")
        file_tokens = 0
        for line in lines:
            cid = line["custom_id"].split("-")[2]
            if cid not in records or line != records[cid]["batch_line"] or cid in seen:
                raise ValueError(f"Unrecognized or duplicate Batch request: {line['custom_id']}")
            seen.add(cid)
            file_tokens += records[cid]["estimated_input_tokens"]
        if file_tokens != item["estimated_input_tokens"]:
            raise ValueError(f"Batch token estimate changed: {name}")
        total_tokens += file_tokens
    if seen != set(records) or total_tokens != summary["estimated_input_tokens"]:
        raise ValueError("Batch file coverage or token total changed")
    return summary, records, files


def summarize(directory, summary):
    selection = [json.loads(path.read_text(encoding="utf-8")) for path in
                 sorted((directory / "selection_results").glob("*.json"))] if (directory / "selection_results").exists() else []
    holdout_count = len(list((directory / "holdout_results").glob("*.json"))) if (directory / "holdout_results").exists() else 0
    status_counts = Counter(row["status"] for row in selection)
    labels = Counter(row["derived"]["label"] for row in selection if row["status"] == "valid")
    operational = {"expected_requests": summary["included"], "selection_ingested": len(selection),
                   "holdout_ingested": holdout_count, "selection_statuses": dict(status_counts),
                   "selection_valid_labels": dict(labels)}
    atomic_json(directory / "selection_only_summary.json", operational)
    return operational


def study_run(directory):
    summary, records, files = validate_run(directory)
    return {**summary, "queue_allowance_tokens": QUEUE_ALLOWANCE}, records, files


def result_location(directory, record):
    split = record["split"]
    return directory / ("selection_results" if split == "selection" else "holdout_results"), {"split": split}


def submit(root, directory, **options):
    return engine.submit(root, directory, validate=study_run, **options)


def reconcile(root, directory, name, **options):
    return engine.reconcile(root, directory, name, validate=study_run, **options)


def status(root, directory, **options):
    return engine.status(root, directory, validate=study_run, **options)


def ingest(root, directory, **options):
    return engine.ingest(root, directory, validate=study_run, locate=result_location, finish=summarize, **options)
