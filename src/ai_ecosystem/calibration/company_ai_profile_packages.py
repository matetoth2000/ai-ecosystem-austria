"""Website evidence ordering, deduplication and token allocation for company profiles."""
from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

from ai_ecosystem.discovery.normalization import normalize_url
from .company_ai_profile_contract import canonical
from .company_ai_profile_tokens import local_tokens
from .company_evidence_selection import calibration_page_sort_key


DEFAULT_CONFIG = "config/company_ai_profile_pilot_v2.yaml"
PRODUCT_SERVICE_SOLUTION_COMPONENTS = frozenset({
    "product", "products", "produkt", "produkte",
    "service", "services", "dienstleistung", "dienstleistungen", "leistung", "leistungen",
    "solution", "solutions", "loesung", "loesungen", "lösung", "lösungen",
})


def load_config(root: Path, path: Path | None = None) -> dict:
    raw = yaml.safe_load((path or root / DEFAULT_CONFIG).read_text(encoding="utf-8"))
    if (raw["contract_id"], raw["mapping_version"]) not in {
            ("company_ai_profile_v1", "company_ai_profile_mapping_v1"),
            ("company_ai_profile_v2", "company_ai_profile_mapping_v2"),
            ("company_ai_profile_v3", "company_ai_profile_mapping_v3"),
            ("company_ai_profile_v4", "company_ai_profile_mapping_v4")}:
        raise ValueError("Unsupported profile contract or label mapping")
    return raw


def tokens_upper_bound(text: str) -> int:
    """Legacy v1 metric, retained for reading old pilot artifacts only."""
    return len(text.encode("utf-8"))


def normalized_url_or_raw(url: str) -> str:
    try:
        return normalize_url(url) or url
    except ValueError:
        return url


def utility_reason(url: str, config: dict) -> str | None:
    components = [unquote(x).casefold() for x in urlsplit(url).path.split("/") if x]
    if any(x in config["utility_exceptions"] for x in components):
        return None
    # A full path component is required; an article titled "privacy in AI" survives.
    return next((x for x in components if x in config["utility_path_components"]), None)


def is_product_service_solution_url(url: str) -> bool:
    components = (unquote(part).casefold() for part in urlsplit(url).path.split("/") if part)
    return any(part in PRODUCT_SERVICE_SOLUTION_COMPONENTS for part in components)


def ai_profile_page_sort_key(page: dict) -> tuple[int, int, int]:
    """Apply the product tier after the existing root/about tiers."""
    url = str(page.get("final_url") or page.get("normalized_url") or page.get("url") or "")
    priority, depth, page_id = calibration_page_sort_key({**page, "normalized_url": url})
    if priority == 2 and not is_product_service_solution_url(url):
        priority = 3
    return priority, depth, page_id


def _visible(package: dict) -> dict:
    return {"company_id": package["company_id"], "company_name": package["company_name"],
            "normalized_domain": package["normalized_domain"], "shared_website": package["shared_website"],
            "coverage": package["coverage"],
            "pages": [{k: p[k] for k in ("page_id", "url", "title", "text", "truncated")}
                      for p in package["pages"]]}


def prepare_profile_candidates(records: list[dict], root: Path, config: dict) -> tuple[list[dict], list[dict]]:
    """Read and deduplicate one website once before comparing multiple budgets."""
    records.sort(key=ai_profile_page_sort_key)
    groups: dict[str, dict] = {}
    excluded = []
    for record in records:
        url = record["final_url"] or record["url"]
        reason = utility_reason(url, config)
        if reason:
            excluded.append({"page_id": str(record["scraped_page_id"]), "url": url, "reason": f"standalone_utility:{reason}"})
            continue
        text = (root / record["text_path"]).read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            continue
        key = hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()
        provenance = {"page_id": str(record["scraped_page_id"]), "url": url}
        if key in groups:
            groups[key]["provenance"].append(provenance)
        else:
            groups[key] = {"page_id": provenance["page_id"], "url": url, "title": record["title"] or "",
                           "text": text, "truncated": False, "provenance": [provenance],
                           "body_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                           "content_id": record["content_id"], "word_count": len(text.split())}
    return list(groups.values()), excluded


def allocate_profile_candidates(company: dict, website: dict, records: list[dict],
                                candidates: list[dict], excluded: list[dict], config: dict) -> dict:
    domain = company["normalized_domain"]
    available = len(candidates)
    base = {"company_id": company["company_id"], "company_name": company["company_name"],
            "normalized_domain": domain, "shared_website": bool(website["mapped_company_count"] > 1),
            "coverage": {}, "pages": []}
    cap = int(config["website_evidence_token_cap"])
    count = (lambda text: local_tokens(text, config)) if "token_counting" in config else tokens_upper_bound
    # Reserve summary digits and omitted counts before filling the page section.
    base["coverage"] = {"available_unique_pages": available, "included_pages": available,
                        "excluded_utility_pages": len(excluded), "duplicate_page_records": len(records)-len(excluded)-available,
                        "omitted_pages": available, "text_truncated_pages": 1}
    selected, omitted = [], []
    oversized_first = None
    for page in candidates:
        public = {k: page[k] for k in ("page_id", "url", "title", "text", "truncated")}
        probe = {**base, "pages": selected + [public]}
        if count(canonical(_visible(probe))) <= cap:
            selected.append(public)
            continue
        if not selected and oversized_first is None:
            oversized_first = public
        omitted.append({"page_id": page["page_id"], "url": page["url"], "reason": "token_budget"})
    # Let later, smaller whole pages fit before using a partial first page.
    if not selected and oversized_first is not None:
        if count(canonical(_visible({**base, "pages": [{**oversized_first, "text": ""}]}))) >= cap:
            raise ValueError("Page metadata alone exceeds evidence budget")
        low, high = 0, len(oversized_first["text"])
        while low < high:
            mid = (low + high + 1) // 2
            prefix = oversized_first["text"][:mid] + "\n[PAGE TEXT TRUNCATED BY TOKEN BUDGET]"
            probe = {**base, "pages": [{**oversized_first, "text": prefix, "truncated": True}]}
            if count(canonical(_visible(probe))) <= cap:
                low = mid
            else:
                high = mid - 1
        selected.append({**oversized_first, "text": oversized_first["text"][:low] +
                         "\n[PAGE TEXT TRUNCATED BY TOKEN BUDGET]", "truncated": True})
        omitted = [item for item in omitted if item["page_id"] != oversized_first["page_id"]]
    base["pages"] = selected
    base["coverage"] = {"available_unique_pages": available, "included_pages": len(selected),
                        "excluded_utility_pages": len(excluded), "duplicate_page_records": len(records)-len(excluded)-available,
                        "omitted_pages": len(omitted), "text_truncated_pages": sum(p["truncated"] for p in selected)}
    if count(canonical(_visible(base))) > cap:
        raise ValueError("Website evidence exceeded local allocation cap after coverage update")
    estimator = ("o200k_base_local_allocation_proxy_not_luna_verified" if "token_counting" in config
                 else "utf8_byte_upper_bound_not_model_tokenizer")
    base["audit"] = {"excluded": excluded, "omitted": omitted,
                     "page_provenance": {p["page_id"]: p["provenance"] for p in candidates},
                     "content_hashes": {p["page_id"]: p["body_hash"] for p in candidates},
                     "content_ids": {p["page_id"]: p["content_id"] for p in candidates},
                     "word_counts": {p["page_id"]: p["word_count"] for p in candidates},
                     "token_estimator": estimator,
                     "website_evidence_allocation_tokens": count(canonical(_visible(base))),
                     "included_text_sha256": hashlib.sha256(canonical(selected).encode("utf-8")).hexdigest()}
    if "token_counting" not in config:
        base["audit"]["website_evidence_token_upper_bound"] = base["audit"]["website_evidence_allocation_tokens"]
    return base


def package_company(company: dict, source: dict, root: Path, config: dict) -> dict:
    domain = company["normalized_domain"]
    website = next(w for w in source["websites"] if w["website_id"] == domain)
    records = [p for p in source["pages"] if p["website_id"] == domain and p["usable"]]
    candidates, excluded = prepare_profile_candidates(records, root, config)
    return allocate_profile_candidates(company, website, records, candidates, excluded, config)
