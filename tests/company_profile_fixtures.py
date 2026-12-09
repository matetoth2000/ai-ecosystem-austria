"""Profile and response fixtures shared by the production and pilot tests."""
import json
from types import SimpleNamespace


def assessment(value, basis="none", status="not_applicable", evidence_ids=None):
    return {"value": value, "confidence": 3, "basis": basis, "status": status,
            "evidence_ids": evidence_ids or [], "reason": "fixture"}


def profile(active=False, adjacent=False, attributed=True, adequacy="sufficient"):
    return {"ai_active": assessment(active), "ai_adjacent": assessment(adjacent),
            "attribution": {"value": attributed, "confidence": 3, "evidence_ids": [], "reason": "fixture"},
            "evidence_adequacy": {"value": adequacy, "confidence": 3, "reason": "fixture"},
            "ai_summary": "", "roles": [], "technologies": [], "entities": [], "relationships": [],
            "evidence": [], "unmapped_findings": []}


def response(value, status="completed"):
    return {"id": "resp_fixture", "model": "gpt-6-luna", "status": status,
            "output": [{"content": [{"type": "output_text", "text": json.dumps(value)}]}],
            "usage": {"input_tokens": 100, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 10},
                      "output_tokens_details": {"reasoning_tokens": 20}}}


class FakeBatches:
    def __init__(self):
        self.remote = []
        self.creates = 0
        self.fail_create = False

    def list(self, **kwargs):
        return SimpleNamespace(data=self.remote, has_more=False)

    def create(self, **kwargs):
        self.creates += 1
        if self.fail_create:
            raise ConnectionError("ambiguous timeout")
        row = {"id": f"batch-{self.creates}", "status": "validating",
               "input_file_id": kwargs["input_file_id"], "metadata": kwargs["metadata"]}
        self.remote.append(row)
        return row

    def retrieve(self, batch_id):
        return next(row for row in self.remote if row["id"] == batch_id)


class FakeFiles:
    def __init__(self):
        self.uploads = 0
        self.contents = {}

    def create(self, **kwargs):
        self.uploads += 1
        return {"id": f"file-{self.uploads}"}

    def content(self, file_id):
        return SimpleNamespace(text=self.contents[file_id])
