"""Resolve explicit and historical batch memberships."""
from __future__ import annotations

from pathlib import Path
import sqlite3

from ai_ecosystem.discovery.discovery_utils import sample_exists, get_sample_company_ids
from ai_ecosystem.evidence.selection import select_companies


def sample_company_ids(database, sample_id):
    """Exact membership first; legacy domain samples retain their firm expansion."""
    with sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        if not sample_exists(connection, sample_id):
            raise ValueError(f'Unknown sample ID: {sample_id}')
        explicit = get_sample_company_ids(connection, sample_id)
        if explicit:
            return sorted(set(explicit))
        columns = {r['name'] for r in connection.execute('PRAGMA table_info(sample_sets)')}
        if 'sample_unit' in columns:
            unit = connection.execute('SELECT sample_unit FROM sample_sets WHERE sample_id=?', (sample_id,)).fetchone()[0]
            if unit == 'company':
                return []  # An empty explicit sample must not expand to sister firms.
        return sorted(c.company_id for c in select_companies(connection, sample_id=sample_id))
