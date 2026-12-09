"""Frozen lexical channels and company-level feature aggregation."""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from ai_ecosystem.evidence.normalization import tokens
from .attribution import distinctive_company_tokens
from .features import summarize


class PhraseMatcher:
    def __init__(self, phrases):
        self.starts = defaultdict(list)
        for phrase in sorted(set(phrases)):
            ts = tuple(tokens(phrase))
            if ts:
                self.starts[ts[0]].append((ts, phrase))

    def match(self, text):
        ts = tokens(text); found = set()
        for i, token in enumerate(ts):
            for seq, phrase in self.starts.get(token, ()):
                if tuple(ts[i:i+len(seq)]) == seq:
                    found.add(phrase)
        return found


def expanded_lexical(contents, pages, relations, cohort, lexicon, config):
    contents = contents.set_index('content_id').body_text.to_dict()
    pages = pages.set_index('scraped_page_id')
    cp = relations[relations.predictive_eligible]
    category = {name: {' '.join(tokens(p)) for p in entry['aliases']} for name, entry in lexicon['categories'].items()}
    channels = {'category_'+k: v for k, v in category.items()}
    for band in ('explicit_ai', 'adjacent', 'ambiguous'):
        channels['band_'+band] = set().union(*(category[k] for k, v in lexicon['categories'].items() if v['band'] == band))
    acronyms = set(lexicon['acronyms']); context = set(lexicon['context_terms'])
    for acronym in sorted(acronyms):
        channels['acronym_'+acronym] = {acronym}
    matcher = PhraseMatcher(set().union(*channels.values()))
    hits = {cid: matcher.match(text) for cid, text in contents.items()}
    title_hits = {pid: matcher.match(str(row.title or '')) for pid, row in pages.iterrows()}
    heading_hits = {pid: matcher.match(str(row.headings_text or '')) for pid, row in pages.iterrows()}
    paragraph_cache = {}
    for cid, text in contents.items():
        if hits[cid]:
            paragraph_cache[cid] = [(set(tokens(p)), matcher.match(p)) for p in text.splitlines() if p.strip()]
    rows = []
    grouped = {cid: group for cid, group in cp.groupby('bvd_id')}
    for company in cohort.itertuples():
        rel = grouped.get(company.bvd_id, cp.iloc[:0])
        unique = sorted(set(rel.content_id)); pids = sorted(set(rel.scraped_page_id))
        name = set(distinctive_company_tokens(company.company_name))
        f = {'bvd_id': company.bvd_id}
        for channel, phrases in channels.items():
            # Acronyms remain separate indicators, not explicit/adjacent phrase support.
            effective = phrases if channel.startswith('acronym_') else phrases-acronyms
            values = [len(hits[cid] & effective) for cid in unique]
            stats = summarize(values, {'support_cap': config['support_cap'], 'top_k': [3, 5]})
            stats.pop('support')
            for key, value in stats.items():
                f[f'lex2_{channel}_{key}'] = value
            for field, mapping in [('title', title_hits), ('heading', heading_hits)]:
                f[f'lex2_{channel}_{field}_presence'] = int(any(mapping[pid] & effective for pid in pids)) if unique else None
            f[f'lex2_{channel}_name_paragraph_support'] = min(config['support_cap'], sum(
                any(ts & name and matches & effective for ts, matches in paragraph_cache.get(cid, [])) for cid in unique)) if unique else None
            if channel.startswith('acronym_'):
                f[f'lex2_{channel}_context_support'] = min(config['support_cap'], sum(
                    any(ts & context and matches & phrases for ts, matches in paragraph_cache.get(cid, [])) for cid in unique)) if unique else None
        rows.append(f)
    return pd.DataFrame(rows).set_index('bvd_id').sort_index()
