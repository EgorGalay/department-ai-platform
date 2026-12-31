"""Remove the platform's own exported front matter before rebuilding it."""

import re


def thesis_body(text: str) -> str:
    pages = [page.strip() for page in text.split("\f")]
    if len(pages) < 3:
        return "\n\n".join(pages)
    cover = " ".join(pages[0].lower().split())
    if not all(marker in cover for marker in (
        "белорусский государственный университет", "кафедра интеллектуальных систем",
        "научный руководитель", "допущена к защите", "минск",
    )):
        return "\n\n".join(pages)

    # Strip page counters only when a whole sequence agrees with the physical pages.
    for side in (0, -1):
        lines = [page.splitlines() for page in pages[1:]]
        if all(len(row) > 1 and row[side].strip() == str(i) for i, row in enumerate(lines, 2)):
            for row in lines:
                row.pop(side)
            pages[1:] = ["\n".join(row).strip() for row in lines]
            break

    if not re.fullmatch(r"содержание|оглавление", pages[1].splitlines()[0].strip(), re.I):
        return text.replace("\f", "\n\n")
    if not re.match(r"^(введение|глава\s+\d+|реферат|abstract)\s*(?:\n|$|\.)", pages[2], re.I):
        return text.replace("\f", "\n\n")
    contents = pages[1].splitlines()[1:]
    if not all(
        not line.strip() or "Обновите оглавление в Word" in line or re.search(r"\d+\s*$", line)
        for line in contents
    ):
        return text.replace("\f", "\n\n")
    return "\n\n".join(pages[2:])
