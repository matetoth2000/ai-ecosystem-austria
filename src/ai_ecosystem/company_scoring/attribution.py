"""Frozen company-name and heading normalization."""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any


LEGAL_FORM_TOKENS = frozenset(
    {
        "ag",
        "aktiengesellschaft",
        "co",
        "company",
        "eg",
        "eu",
        "gmbh",
        "group",
        "gruppe",
        "holding",
        "inc",
        "incorporated",
        "kg",
        "kgaa",
        "limited",
        "llc",
        "ltd",
        "mbh",
        "og",
        "society",
        "stiftung",
        "verein",
    }
)


GENERIC_NAME_TOKENS = frozenset(
    {
        "and",
        "austria",
        "der",
        "des",
        "die",
        "for",
        "fur",
        "mit",
        "of",
        "osterreich",
        "the",
        "und",
        "von",
    }
)


def normalize_lexical(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(re.findall(r"[a-z0-9]+", ascii_text))


def lexical_tokens(value: Any) -> tuple[str, ...]:
    return tuple(normalize_lexical(value).split())


def distinctive_company_tokens(company_name: Any) -> tuple[str, ...]:
    result: list[str] = []
    for token in lexical_tokens(company_name):
        if len(token) < 3 or token in LEGAL_FORM_TOKENS or token in GENERIC_NAME_TOKENS:
            continue
        if token not in result:
            result.append(token)
    return tuple(result)


def parse_headings(value: Any) -> str:
    if isinstance(value, list):
        headings = value
    else:
        try:
            headings = json.loads(str(value or "[]"))
        except (json.JSONDecodeError, TypeError):
            headings = []
    output = []
    for heading in headings if isinstance(headings, list) else []:
        output.append(str(heading.get("text", "")) if isinstance(heading, dict) else str(heading))
    return " ".join(output)
