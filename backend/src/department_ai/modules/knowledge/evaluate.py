"""Collect top-five retrieval metadata or replay it offline at another threshold."""

import argparse
import csv
import sys
from pathlib import Path
from typing import TextIO
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter


class Hit(BaseModel):
    subject: str
    filename: str
    chunk_index: int
    score: float = Field(ge=0, le=1)


class Case(BaseModel):
    subject: str
    question: str
    expected_source: str
    hits: list[Hit]

    def rank(self, threshold: float) -> int | None:
        hits = [item for item in self.hits if item.score >= threshold]
        if not self.expected_source:
            return int(not hits)
        return next(
            (i for i, hit in enumerate(hits, 1) if hit.filename == self.expected_source), None
        )


def collect(organization: UUID, source: TextIO | None = None) -> list[Case]:
    from department_ai.core.config.settings import get_settings
    from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

    settings = get_settings().model_copy(update={"rag_min_score": 0.0})
    if settings.offline_mode:
        raise ValueError("Сбор векторных результатов недоступен в автономном режиме")
    service = KnowledgeService(settings)
    cases = []
    for row in csv.DictReader(source if source is not None else sys.stdin):
        points = service.search(organization, row["question"], row["subject"])
        hits = []
        for point in points:
            payload = point["payload"]
            if (
                not isinstance(payload, dict)
                or payload.get("organization_id") != str(organization)
                or payload.get("subject") != row["subject"]
            ):
                raise ValueError("Нарушена граница организации или предмета")
            hits.append(Hit.model_validate({**payload, "score": point["score"]}))
        cases.append(Case.model_validate({**row, "hits": hits}))
    if not cases:
        raise ValueError("Нет контрольных вопросов")
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--collect", type=UUID, metavar="ORG_ID")
    source.add_argument("--replay", type=Path, metavar="JSON")
    parser.add_argument("--threshold", type=float, default=0.45)
    args = parser.parse_args()
    if not 0 <= args.threshold <= 1:
        parser.error("Порог должен быть от 0 до 1")
    if args.collect:
        cases = collect(args.collect)
        sys.stdout.write(TypeAdapter(list[Case]).dump_json(cases, indent=2).decode() + "\n")
        return
    cases = TypeAdapter(list[Case]).validate_json(args.replay.read_text(encoding="utf-8-sig"))
    if not cases:
        parser.error("Нет контрольных вопросов")
    positive = negative = correct = rejected = 0
    reciprocal = 0.0
    for case in cases:
        if any(hit.subject != case.subject for hit in case.hits):
            parser.error("В выдаче смешаны предметы")
        rank = case.rank(args.threshold)
        if case.expected_source:
            positive += 1
            if rank:
                correct += 1
                reciprocal += 1 / rank
        else:
            negative += 1
            rejected += int(bool(rank))
        sys.stdout.write(f"{'OK' if rank else 'FAIL'} | {case.subject} | {case.question}\n")
    if positive:
        sys.stdout.write(f"Hit@5: {correct}/{positive}, MRR@5: {reciprocal / positive:.3f}\n")
    if negative:
        sys.stdout.write(f"Верные пустые выдачи: {rejected}/{negative}\n")


if __name__ == "__main__":
    main()
