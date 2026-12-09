"""Numerical acceptance for the three frozen cross-platform regressions."""
import csv
from decimal import Decimal
from itertools import combinations
import math
from statistics import median

TRIAL_SELECTED_ATOL = 2 ** -51
COHORT_SELECTED_ATOL = 2 ** -50
COHORT_REFERENCE_ATOL = 2 ** -49


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"{path}: missing or duplicate CSV columns")
        rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"{path}: malformed CSV row")
    return rows


def scored_rows(rows, column, expected_scored):
    ids = [row["bvd_id"] for row in rows]
    if not all(ids) or len(set(ids)) != len(ids):
        raise ValueError("Missing or repeated company ID")
    scored = {}
    for row in rows:
        company, state, value = row["bvd_id"], row["state"], row[column]
        if state == "NO_EVIDENCE" and value == "":
            continue
        if state != "PROCESSABLE" or value == "":
            raise ValueError(f"Unexpected score or state for {company}")
        number = Decimal(value)
        if not number.is_finite() or not math.isfinite(float(number)):
            raise ValueError(f"Non-finite score for {company}")
        scored[company] = number
    if len(scored) != expected_scored:
        raise ValueError(f"Expected {expected_scored} scored companies, got {len(scored)}")
    return scored


def compare_scores(left, right, column, *, total, scored, atol, cutoff=None, check_zero=False):
    """Check exact row metadata and ranking before applying the frozen numeric bound."""
    if len(left) != total or len(right) != total:
        raise ValueError(f"Expected {total} rows on each platform")
    if [{k: v for k, v in row.items() if k != column} for row in left] != [
        {k: v for k, v in row.items() if k != column} for row in right
    ]:
        raise ValueError("Ordered IDs, states or other exact fields differ")
    mac = scored_rows(left, column, scored)
    linux = scored_rows(right, column, scored)
    if mac.keys() != linux.keys():
        raise ValueError("Unscored positions differ")
    if cutoff is not None and ({c for c in mac if mac[c] >= cutoff} != {c for c in linux if linux[c] >= cutoff}):
        raise ValueError("Cutoff membership differs")
    if check_zero and ({c for c in mac if mac[c] > 0} != {c for c in linux if linux[c] > 0}):
        raise ValueError("Zero decision boundary differs")

    # The scorers output binary64. The cutoff above uses the original CSV decimals,
    # matching the production profiling parser.
    x = {c: float(value) for c, value in mac.items()}
    y = {c: float(value) for c, value in linux.items()}
    tied = 0
    for a, b in combinations(x, 2):
        before = (x[a] < x[b], x[a] == x[b])
        if before != (y[a] < y[b], y[a] == y[b]):
            raise ValueError(f"Ranking or tie differs for {a} and {b}")
        tied += before[1]

    differences = {c: abs(x[c] - y[c]) for c in x if x[c] != y[c]}
    maximum = max(differences.values(), default=0.0)
    if maximum > atol:
        raise ValueError(f"Maximum absolute score difference {maximum} exceeds {atol}")
    return {
        "exact": scored - len(differences),
        "changed": len(differences),
        "unscored": total - scored,
        "max_absolute_difference": maximum,
        "median_absolute_difference": median(abs(x[c] - y[c]) for c in x),
        "tied_pairs": tied,
    }
