import re
from dataclasses import dataclass

DEFINITION = re.compile(
    r"^([А-ЯЁA-Z][\w «»-]{2,65}?)\s+(?:[—–-]\s+|(?:называется|называют|обозначает|это)\s+)(.{12,})$"
)


@dataclass(frozen=True)
class Card:
    question: str
    answer: str
    chunk_index: int


def build_cards(excerpts: list[tuple[int, str]]) -> list[Card]:
    cards: list[Card] = []
    seen: set[str] = set()
    for index, text in excerpts:
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text.strip()):
            sentence = re.sub(r"^(?:ВВЕДЕНИЕ|ЗАКЛЮЧЕНИЕ)\s+", "", sentence)
            if not 30 <= len(sentence) <= 420 or sentence[-1] not in ".!?":
                continue
            match = DEFINITION.match(sentence)
            if not match or match[1].casefold() in seen:
                continue
            if re.match(r"^(его|ее|её|их|он|она|оно|они|это|эти|в этой|в этом)\b", sentence, re.I):
                continue
            seen.add(match[1].casefold())
            cards.append(
                Card(
                    "Восстановите начало определения: …" + sentence[match.end(1) :], sentence, index
                )
            )
            if len(cards) == 5:
                return cards
    return cards
