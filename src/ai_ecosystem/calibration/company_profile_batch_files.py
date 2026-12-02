"""Batch request file packing, limits and atomic JSON writes."""
import os
from pathlib import Path

from .company_ai_profile_contract import canonical
from .company_modeling_common import file_hash


MAX_REQUESTS = 50_000
MAX_FILE_BYTES = 200_000_000
TARGET_FILE_BYTES = 100_000_000
TARGET_FILE_TOKENS = 10_000_000
QUEUE_HEADROOM = 1.2


def atomic_json(path: Path, value: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(canonical(value) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def pack_files(records: list[dict], output: Path) -> list[dict]:
    files, lines, size, tokens = [], [], 0, 0
    def flush():
        nonlocal lines, size, tokens
        if not lines:
            return
        path = output / f"batch_{len(files)+1:04d}.jsonl"
        if path.exists():
            if path.read_bytes() != "".join(lines).encode("utf-8"):
                raise ValueError(f"Incompatible existing Batch file: {path}")
        else:
            tmp = path.with_suffix(".jsonl.tmp")
            if tmp.exists():
                if tmp.read_bytes() != "".join(lines).encode("utf-8"):
                    raise ValueError(f"Incompatible interrupted Batch file: {tmp}")
            else:
                with tmp.open("x", encoding="utf-8") as handle:
                    handle.writelines(lines)
            os.replace(tmp, path)
        if path.stat().st_size != size or size > MAX_FILE_BYTES or len(lines) > MAX_REQUESTS:
            raise ValueError("Batch file size or count mismatch")
        files.append({"path": str(path), "requests": len(lines), "bytes": size,
                      "estimated_input_tokens": tokens, "sha256": file_hash(path)})
        lines, size, tokens = [], 0, 0
    for record in records:
        line = canonical(record["batch_line"]) + "\n"
        encoded = len(line.encode("utf-8"))
        if encoded > TARGET_FILE_BYTES:
            raise ValueError("Single request exceeds conservative file target")
        if lines and (size + encoded > TARGET_FILE_BYTES or len(lines) >= MAX_REQUESTS or
                      tokens + record["estimated_input_tokens"] > TARGET_FILE_TOKENS):
            flush()
        lines.append(line); size += encoded; tokens += record["estimated_input_tokens"]
    flush()
    return files
