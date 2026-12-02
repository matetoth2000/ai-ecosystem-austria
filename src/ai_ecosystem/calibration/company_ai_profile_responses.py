"""Parse model responses and validate evidence-grounded profiles."""
import json
from datetime import UTC, datetime

from .company_ai_profile_contract import derive_label, validate_profile


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def extract_text(raw: dict) -> tuple[str, bool]:
    parts = []
    refused = False
    for output in raw.get("output", []) or []:
        for content in output.get("content", []) or []:
            if content.get("type") == "refusal" or content.get("refusal"):
                refused = True
            if content.get("type") == "output_text":
                parts.append(content.get("text", ""))
    return "".join(parts), refused


def parse_response(raw: dict, package: dict, schema: dict, *,
                   contract_id: str = "company_ai_profile_v1",
                   mapping_version: str = "company_ai_profile_mapping_v1") -> dict:
    usage = raw.get("usage") or {}
    base = {"response_id": raw.get("id"), "returned_model": raw.get("model"), "usage": usage,
            "completed_at": now(), "raw_status": raw.get("status")}
    if raw.get("status") != "completed":
        return {**base, "status": "incomplete_output", "detail": raw.get("incomplete_details"), "profile": None,
                "derived": derive_label(None, status="incomplete_output", mapping_version=mapping_version)}
    text, refused = extract_text(raw)
    if refused:
        return {**base, "status": "refusal", "profile": None, "derived": derive_label(None, status="refusal", mapping_version=mapping_version)}
    try:
        profile = json.loads(text)
    except (ValueError, TypeError) as exc:
        return {**base, "status": "invalid_schema", "detail": str(exc), "profile": None,
                "derived": derive_label(None, status="invalid_schema", mapping_version=mapping_version)}
    try:
        profile = validate_profile(profile, package, schema, contract_id=contract_id)
    except ValueError as exc:
        detail = str(exc)
        status = "invalid_schema" if detail.startswith("invalid_schema") else (
            "failed_exact_quote" if detail.startswith("ungrounded_quote") else "invalid_references_or_contract")
        return {**base, "status": status, "detail": detail, "profile": profile,
                "derived": derive_label(None, status=status, mapping_version=mapping_version)}
    return {**base, "status": "valid", "profile": profile,
            "derived": derive_label(profile, mapping_version=mapping_version)}
