"""Company membership and page ordering shared by inference and research."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import unquote, urlsplit


ABOUT_COMPANY_PATH_COMPONENTS = frozenset(
    {
        "about",
        "about-us",
        "company",
        "unternehmen",
        "ueber-uns",
        "über-uns",
        "ueber",
    }
)


@dataclass(frozen=True)
class CompanyRecord:
    company_id: str
    company_name: str | None
    domain: str | None
    nace_code: str | None
    city: str | None
    postal_code: str | None
    mark: str | None
    raw_url: str | None
    normalized_url: str | None
    domain_category: str | None
    representation_level: str | None
    sample_domains: tuple[str, ...]


def calibration_page_sort_key(page: dict[str, Any]) -> tuple[int, int, int]:
    """Order blind evidence structurally without using page content or scores."""
    url = str(page.get("normalized_url") or page.get("url") or "")
    path = urlsplit(url).path
    components = [unquote(component).casefold() for component in path.split("/") if component]
    depth = len(components)
    if depth == 0:
        priority = 0
    elif any(component in ABOUT_COMPANY_PATH_COMPONENTS for component in components):
        priority = 1
    else:
        priority = 2
    return priority, depth, int(page["scraped_page_id"])


def select_companies(
    connection: sqlite3.Connection,
    *,
    sample_id: str,
    company_ids: Iterable[str] = (),
    domain: str | None = None,
    company_limit: int | None = None,
) -> list[CompanyRecord]:
    """Select focal companies, preferring exact company membership when present."""
    requested_ids = tuple(dict.fromkeys(company_ids))
    has_explicit_companies = connection.execute(
        """
        SELECT 1
        FROM sqlite_master
        WHERE type = 'table' AND name = 'sample_companies'
          AND EXISTS (SELECT 1 FROM sample_companies WHERE sample_id = ?)
        """,
        (sample_id,),
    ).fetchone()
    if has_explicit_companies:
        where = ["EXISTS (SELECT 1 FROM sample_companies sc WHERE sc.sample_id = ? AND sc.company_id = f.bvd_id)"]
    else:
        where = ["EXISTS (SELECT 1 FROM sample_domains sd WHERE sd.sample_id = ? AND (sd.domain = f.normalized_domain OR sd.domain IN (SELECT fu.domain FROM firm_urls fu WHERE fu.bvd_id = f.bvd_id)))"]
    params: list[Any] = [sample_id]
    if requested_ids:
        where.append("f.bvd_id IN ({})".format(", ".join("?" for _ in requested_ids)))
        params.extend(requested_ids)
    if domain:
        where.append("(f.normalized_domain = ? OR EXISTS (SELECT 1 FROM firm_urls fu WHERE fu.bvd_id = f.bvd_id AND fu.domain = ?))")
        params.extend([domain, domain])
    limit_clause = " LIMIT ?" if company_limit is not None else ""
    if company_limit is not None:
        params.append(company_limit)
    rows = connection.execute(
        f"""
        SELECT
            f.bvd_id, f.firm_name, f.normalized_domain, f.nace_code, f.city,
            f.postal_code, f.mark, f.raw_url, f.normalized_url,
            d.domain_category, d.representation_level
        FROM firms f
        LEFT JOIN domains d ON d.domain = f.normalized_domain
        WHERE {' AND '.join(where)}
        ORDER BY f.bvd_id ASC{limit_clause}
        """,
        params,
    ).fetchall()
    companies: list[CompanyRecord] = []
    for row in rows:
        if has_explicit_companies:
            related_domains = connection.execute(
                """
                SELECT DISTINCT normalized_domain AS domain
                FROM sample_companies
                WHERE sample_id = ? AND company_id = ? AND normalized_domain IS NOT NULL
                ORDER BY normalized_domain
                """,
                (sample_id, row["bvd_id"]),
            ).fetchall()
        else:
            related_domains = connection.execute(
                """
                SELECT DISTINCT sd.domain
                FROM sample_domains sd
                LEFT JOIN firm_urls fu ON fu.domain = sd.domain AND fu.bvd_id = ?
                WHERE sd.sample_id = ? AND (sd.domain = ? OR fu.bvd_id IS NOT NULL)
                ORDER BY sd.domain
                """,
                (row["bvd_id"], sample_id, row["normalized_domain"]),
            ).fetchall()
        sample_domains = tuple(str(item["domain"]) for item in related_domains)
        primary_domain = row["normalized_domain"] or (sample_domains[0] if sample_domains else None)
        companies.append(
            CompanyRecord(
                company_id=str(row["bvd_id"]), company_name=row["firm_name"], domain=primary_domain,
                nace_code=row["nace_code"], city=row["city"], postal_code=row["postal_code"],
                mark=row["mark"], raw_url=row["raw_url"], normalized_url=row["normalized_url"],
                domain_category=row["domain_category"], representation_level=row["representation_level"],
                sample_domains=sample_domains,
            )
        )
    return companies
