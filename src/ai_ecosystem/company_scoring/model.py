"""Inference classes for the migrated, fitted company model."""
from __future__ import annotations

from collections import Counter

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.preprocessing import normalize

from ai_ecosystem.evidence.normalization import tokens
from .lexical import PhraseMatcher


SELECTED_BLOCKS = ('body_mean', 'titles_mean', 'N', 'L2', 'G3')


def ngrams(text, maximum):
    words = tokens(text)
    return [' '.join(words[i:i + n]) for n in range(1, maximum + 1)
            for i in range(len(words) - n + 1)]


class FrozenText:
    """Apply the fitted page vocabulary and IDF, then average pages per company."""

    def transform(self, documents, ids):
        means = []
        width = len(self.vocabulary)
        if not width:
            return sparse.csr_matrix((len(ids), 0))
        for company_id in ids:
            pages = sorted(dict(documents[company_id]).items())
            if not pages:
                means.append(sparse.csr_matrix((1, width)))
                continue
            rows, columns, weights = [], [], []
            for row, (_, text) in enumerate(pages):
                counts = Counter(ngrams(text, self.config['text']['ngram_max']))
                for term, count in counts.items():
                    if term in self.vocabulary:
                        col = self.vocabulary[term]
                        rows.append(row)
                        columns.append(col)
                        weights.append((1 + np.log(count)) * self.idf[col])
            matrix = normalize(sparse.csr_matrix((weights, (rows, columns)), shape=(len(pages), width)))
            mean_weights = sparse.csr_matrix(np.ones((1, len(pages))) / len(pages))
            means.append(mean_weights @ matrix)
        return normalize(sparse.vstack(means, format='csr'))


class NumericBlock:
    """Apply the stored column order, imputation, mask and scale."""

    def transform(self, values):
        transformed = self.imputer.transform(values[self.columns])[:, self.keep]
        if self.scaler is None:
            return sparse.csr_matrix((len(values), 0))
        return sparse.csr_matrix(normalize(self.scaler.transform(transformed)))


class CleanGrounded:
    """Match the fitted phrase aliases against each company's distinct pages."""

    def transform(self, documents, ids):
        phrases = sorted({phrase for aliases in self.aliases for phrase in aliases})
        matcher = PhraseMatcher(phrases)
        columns = {phrase: i for i, phrase in enumerate(phrases)}
        matches = {}
        rows, cols = [], []
        for i, company_id in enumerate(ids):
            found = set()
            for identity, text in documents[company_id]:
                if identity not in matches:
                    matches[identity] = matcher.match(text)
                found.update(matches[identity])
            for phrase in sorted(found):
                rows.append(i)
                cols.append(columns[phrase])
        raw = sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(ids), len(phrases)))
        parts = [sparse.csr_matrix(raw[:, [columns[p] for p in aliases]].max(axis=1))
                 for aliases in self.aliases]
        if not parts:
            return sparse.csr_matrix((len(ids), 0))
        return normalize(sparse.hstack(parts, format='csr'))


class FrozenCompanyScorer:
    """Evaluate the selected model on processable companies in input order."""

    def __init__(self, model, candidate, fitted, names, provenance):
        self.model = model
        self.candidate = candidate
        self.fitted = fitted
        self.names = names
        self.provenance = provenance

    def score(self, ids, documents, numeric, lexical, states):
        if len(set(ids)) != len(ids):
            raise ValueError('Duplicate company IDs')
        ordered_states = states.loc[ids]
        if not set(ordered_states) <= {'PROCESSABLE', 'NO_EVIDENCE'}:
            raise ValueError('Unresolved evidence state')
        parts = []
        for block in SELECTED_BLOCKS:
            if block.endswith('_mean'):
                channel = block.removesuffix('_mean')
                matrix = self.fitted[channel].transform(documents[channel], ids)
            elif block == 'G3':
                matrix = self.fitted[block].transform(documents['body'], ids)
            else:
                values = lexical if block == 'L2' else numeric
                matrix = self.fitted[block].transform(values.loc[ids])
            if matrix.shape[1] != len(self.names[block]):
                raise ValueError('Frozen feature width mismatch')
            parts.append(matrix)
        features = sparse.hstack(parts, format='csr')
        processable = ordered_states.eq('PROCESSABLE').to_numpy()
        scores = np.full(len(ids), np.nan)
        if processable.any():
            scores[processable] = self.model.decision_function(features[processable])
        return pd.DataFrame({'bvd_id': ids, 'state': ordered_states.to_numpy(), 'score': scores})
