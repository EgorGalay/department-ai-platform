"""Summarize a bounded interval of backend logs from stdin."""

import json
import sys
from collections import Counter, deque
from math import ceil
from threading import Lock
from time import monotonic


def latency(values):
    if not values:
        return None
    values.sort()
    return {f"p{p}": values[ceil(len(values) * p / 100) - 1] for p in (50, 95)}


def parse_records(lines):
    for line in lines:
        try:
            record = json.loads(line[line.index("{") :])
        except ValueError:
            continue
        yield record


def summarize(lines):
    return aggregate(parse_records(lines))


def aggregate(records):
    groups = {"combined": [], "documents": []}
    for record in records:
        mode = record.get("chat_mode")
        if mode not in ("combined", "documents"):
            continue
        if record.get("outcome") not in ("ok", "error", "limited", "no_match", "interrupted"):
            continue
        if type(record.get("duration_ms")) is int:
            groups[mode].append(record)

    report = {}
    for mode, rows in groups.items():
        answers = [r for r in rows if r["outcome"] in ("ok", "limited")]
        report[mode] = {
            "requests": len(rows),
            "outcomes": Counter(r["outcome"] for r in rows),
            "first_text_ms": latency(
                [r["first_text_ms"] for r in answers if type(r.get("first_text_ms")) is int]
            ),
            "duration_ms": latency([r["duration_ms"] for r in answers]),
        }
    return report


class RecentChats:
    def __init__(self):
        self.rows = deque(maxlen=10_000)
        self.lock = Lock()

    def add(self, organization, record):
        with self.lock:
            self.rows.append((monotonic(), organization, record))

    def report(self, organization):
        cutoff = monotonic() - 3600
        with self.lock:
            rows = [row for when, org, row in self.rows if org == organization and when >= cutoff]
        return aggregate(rows)


if __name__ == "__main__":
    print(json.dumps(summarize(sys.stdin), indent=2))
