"""Export private, trial-scoped read-only verification inputs for the saved Mac trial."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

SAMPLE = "fresh_acquisition_trial_20261119_v1"
CAL = Path("data/interim/calibration")
MODEL = Path("data/interim/production_models/cleaned_grounded_combined")
MODEL_SHA256 = "42a2f7507fbb15c5c38f2c21712b95879b1646d2e801bd1af89dc486701cc176"


def copy_relative(root, output, relative):
    source = (root / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not source.is_relative_to(root):
        raise ValueError(f"Unexpected reference path {relative}")
    destination = output / relative
    destination.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source, destination)


def source_stamp(db):
    if any(Path(str(db) + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("Export requires a quiescent research DB without a WAL or rollback journal")
    stat = db.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def export_rows(root, output):
    source = root / "db/ai_ecosystem.sqlite"
    before = source_stamp(source)
    with closing(sqlite3.connect(output / "replay.sqlite", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS r", (source.as_uri() + "?mode=ro&immutable=1",))
        # Main holds only the trial projection. Every source table is explicitly qualified.
        def copy_rows(table, where, parameters=()):
            db.execute(f"CREATE TABLE main.{table} AS SELECT * FROM r.{table} WHERE {where}", parameters)

        for table in ("sample_sets", "sample_domains", "sample_companies"):
            copy_rows(table, "sample_id=?", (SAMPLE,))
        copy_rows("firm_urls", "bvd_id IN (SELECT company_id FROM main.sample_companies)")
        db.execute("""CREATE TEMP TABLE hosts AS SELECT domain FROM main.sample_domains
                      UNION SELECT domain FROM main.firm_urls WHERE is_primary=1""")
        hosts = "IN (SELECT domain FROM temp.hosts)"
        copy_rows("domains", "domain " + hosts)
        # Attribution uses all firms sharing a selected website.
        copy_rows("firms", "normalized_domain " + hosts + " OR bvd_id IN (SELECT company_id FROM main.sample_companies)")
        copy_rows("scraped_pages", "domain " + hosts)
        copy_rows("extracted_pages", "scraped_page_id IN (SELECT scraped_page_id FROM main.scraped_pages)")
        copy_rows("page_features", "extracted_page_id IN (SELECT extracted_page_id FROM main.extracted_pages)")
        paths = db.execute("""SELECT text_path,metadata_path FROM main.extracted_pages
                              WHERE extraction_status='success'""").fetchall()
        if len(paths) != 4222 or db.execute("SELECT COUNT(*) FROM main.sample_companies").fetchone()[0] != 100:
            raise ValueError("Unexpected Mac trial membership or extraction coverage")
        db.commit()
    for pair in paths:
        for value in filter(None, pair):
            relative = Path(value)
            if relative.parts[:2] != ("data", "extracted"):
                raise ValueError(f"Unexpected evidence path {relative}")
            copy_relative(root, output, relative)
    if source_stamp(source) != before:
        raise RuntimeError("The reference database changed during export")


def export(root, directory):
    for name in ("migration.json", "complete.json", "manifest.json", "model.joblib"):
        copy_relative(root, directory, MODEL / name)
    record = json.loads((directory / MODEL / "migration.json").read_bytes())
    model_hash = hashlib.sha256((directory / MODEL / "model.joblib").read_bytes()).hexdigest()
    if not model_hash == record["model_sha256"] == MODEL_SHA256:
        raise ValueError("Migrated model checksum mismatch")
    dataset = CAL / "company_modeling_datasets/company_ai_relevance_v1"
    for name in ("manifest.json", "config_snapshot.json", "companies.parquet", "company_websites.parquet",
                 "pages.parquet", "contents.parquet", "websites.parquet"):
        copy_relative(root, directory, dataset / name)
    copy_relative(root, directory, CAL / "company_score_analysis/independent_validation_holdout_v1/policy_freeze.json")
    encoding_url = b"https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
    copy_relative(root, directory, Path(".cache/tiktoken") / hashlib.sha1(encoding_url).hexdigest())
    saved = root / CAL / "company_profiles" / f"{SAMPLE}_200scenario_v1"
    baseline = directory / "baseline"
    baseline.mkdir()
    for name in ("input_scores.csv", "company_manifest.jsonl", "batch_0001.jsonl",
                 "report.json", "report.md", "company_results.csv", "raw_results/batch_0001.jsonl.output.jsonl"):
        copy_relative(saved, baseline, Path(name))
    export_rows(root, directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New private directory on authorized local storage")
    args = parser.parse_args()
    target = args.destination.absolute()
    if target.exists() or target.is_symlink():
        parser.error("Choose a new destination")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        output = Path(temp) / "trial"
        output.mkdir(mode=0o700)
        export(Path(__file__).resolve().parents[2], output)
        output.rename(target)
