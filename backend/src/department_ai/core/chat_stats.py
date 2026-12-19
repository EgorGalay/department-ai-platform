"""Summarize a bounded interval of backend logs from stdin."""

import json
import sys
from collections import Counter
from math import ceil


def latency(values):
    if not values:
        return None
    values.sort()
    return {f"p{p}": values[ceil(len(values) * p / 100) - 1] for p in (50, 95)}


def summarize(lines):
    groups = {"combined": [], "documents": []}
    for line in lines:
        try:
            record = json.loads(line[line.index("{") :])
        except ValueError:
            continue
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


if __name__ == "__main__":
    print(json.dumps(summarize(sys.stdin), indent=2))
