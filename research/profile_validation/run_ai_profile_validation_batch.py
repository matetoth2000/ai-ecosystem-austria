"""Explicit submit/status/ingest workflow for the finalized AI-profile Batch."""
import argparse
import json
from pathlib import Path

from ai_ecosystem.db.init_db import find_project_root
from ai_ecosystem.calibration.company_profile_batch_engine import QUEUE_ALLOWANCE, ingest, reconcile, status, submit, validate_run
from .finalize_ai_profile_validation_batch import FINAL_OUTPUT


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=Path(FINAL_OUTPUT))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("dry-run")
    submit_parser = sub.add_parser("submit")
    submit_parser.add_argument("--confirm-paid", action="store_true")
    submit_parser.add_argument("--file")
    reconcile_parser = sub.add_parser("reconcile")
    reconcile_parser.add_argument("--file", required=True)
    reconcile_parser.add_argument("--confirm-remote-absent", action="store_true")
    sub.add_parser("status")
    sub.add_parser("ingest")
    sub.add_parser("report")
    args = parser.parse_args()
    root = find_project_root()
    directory = args.run_dir if args.run_dir.is_absolute() else root / args.run_dir
    if args.command == "dry-run":
        summary, _, _ = validate_run(directory)
        result = {"requests": summary["included"], "splits": summary["splits"],
                  "files": summary["files"], "queue_headroom_tokens": summary["queue_headroom_tokens"],
                  "user_confirmed_queue_allowance": QUEUE_ALLOWANCE}
    elif args.command == "submit":
        result = submit(root, directory, file_name=args.file, confirm_paid=args.confirm_paid)
    elif args.command == "reconcile":
        result = reconcile(root, directory, args.file, confirm_remote_absent=args.confirm_remote_absent)
    elif args.command == "status":
        result = status(root, directory)
    elif args.command == "ingest":
        result = ingest(root, directory)
    else:
        path = directory / "selection_only_summary.json"
        result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"message": "No selection results ingested"}
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
