"""Read-only reconciliation of knowledge document metadata and Qdrant points."""

import json
import sys
from collections import Counter, defaultdict
from urllib.request import Request, urlopen
from uuid import UUID, uuid5

from sqlalchemy import select

from department_ai.infrastructure.database.session import SessionLocal, settings
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument, VectorCleanup
from department_ai.modules.knowledge.infrastructure.service import COLLECTION


def scroll(url):
    endpoint = f"{url.rstrip('/')}/collections/{COLLECTION}/points/scroll"
    body = {
        "limit": 256,
        "with_vector": False,
        "with_payload": ["organization_id", "document_id", "chunk_index", "subject", "filename"],
    }
    offsets = set()
    while True:
        request = Request(
            endpoint, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        with urlopen(request, timeout=30) as response:
            page = json.load(response)["result"]
        if not isinstance(page["points"], list):
            raise ValueError("Invalid page")
        yield from page["points"]
        offset = page["next_page_offset"]
        if offset is None:
            return
        if type(offset) not in (int, str) or offset in offsets:
            raise ValueError("Invalid cursor")
        offsets.add(offset)
        body["offset"] = offset


def reconcile(documents, pending, points):
    docs = {doc.id: doc for doc in documents}
    seen = defaultdict(set)
    issues = defaultdict(Counter)
    total = 0
    for point in points:
        total += 1
        payload = point.get("payload") or {}
        try:
            doc_id = UUID(str(payload.get("document_id")))
        except ValueError:
            issues["unknown"]["invalid_payload"] += 1
            continue
        errors = issues[str(doc_id)]
        doc = docs.get(doc_id)
        org = payload.get("organization_id")
        if doc is None:
            queued = doc_id in pending and str(pending[doc_id]) == org
            errors["pending_cleanup" if queued else "orphan"] += 1
            continue
        if org != str(doc.organization_id):
            errors["wrong_organization"] += 1
            continue
        idx = payload.get("chunk_index")
        if type(idx) is not int or not 1 <= idx <= doc.chunk_count:
            errors["invalid_index"] += 1
            continue
        if idx in seen[doc_id]:
            errors["duplicate"] += 1
        seen[doc_id].add(idx)
        if point.get("id") != str(uuid5(doc_id, str(idx - 1))):
            errors["wrong_point_id"] += 1
        if payload.get("subject") != doc.subject or payload.get("filename") != doc.filename:
            errors["stale_metadata"] += 1

    for doc_id, doc in docs.items():
        missing = doc.chunk_count - len(seen[doc_id])
        if missing:
            issues[str(doc_id)]["missing"] = missing
        if doc_id in pending:
            issues[str(doc_id)]["active_cleanup_job"] = 1
    return {
        "documents": len(docs),
        "expected_points": sum(doc.chunk_count for doc in docs.values()),
        "actual_points": total,
        "queued_jobs": len(pending),
        "issues": {key: counts for key, counts in issues.items() if counts},
    }


def main():
    if settings.offline_mode:
        print("This audit requires the server index.", file=sys.stderr)
        return 2
    try:
        with SessionLocal() as db:
            documents = db.scalars(select(KnowledgeDocument)).all()
            pending = {
                job.document_id: job.organization_id for job in db.scalars(select(VectorCleanup))
            }
        report = reconcile(documents, pending, scroll(settings.qdrant_url))
    except Exception as error:
        print(f"Index audit incomplete ({type(error).__name__})", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    sys.exit(main())
