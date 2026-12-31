"""Inspect ordinary body text without mutating the original paragraph properties."""

import re
from dataclasses import dataclass
from xml.etree.ElementTree import Element

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TARGET = ("times new roman", "28")
SPECIAL = {
    W + tag
    for tag in (
        "drawing",
        "pict",
        "object",
        "fldChar",
        "instrText",
        "hyperlink",
        "br",
        "tab",
        "numPr",
        "sectPr",
        "vertAlign",
        "sym",
        "footnoteReference",
        "rStyle",
        "endnoteReference",
    )
}
CAPTION = re.compile(
    r"^(рисунок|таблица|(?:продолжение|окончание) таблицы|рис\.|примечание|формула|листинг)\s*\d",
    re.I,
)


@dataclass(frozen=True)
class LayoutReport:
    body_found: bool
    checked: int
    candidates: list[int]
    mixed: list[int]
    page_breaks: int
    sections: int
    cover: list[int]


def _value(node: Element, tag: str) -> str | None:
    child = node.find(W + tag)
    return child.get(W + "val") if child is not None else None


def _font(node: Element, inherited: tuple[str, str]) -> tuple[str, str]:
    family, size = inherited
    props = node.find(W + "rPr")
    if props is None:
        return inherited
    fonts = props.find(W + "rFonts")
    if fonts is not None:
        family = fonts.get(W + "hAnsi") or fonts.get(W + "ascii") or family
        if fonts.get(W + "hAnsiTheme") or fonts.get(W + "asciiTheme"):
            family = "theme"
    return family.casefold(), _value(props, "sz") or size


def _paragraph_fonts(styles: Element) -> dict[str, tuple[str, str]]:
    defaults = styles.find(W + "docDefaults/" + W + "rPrDefault")
    base = _font(defaults, ("", "")) if defaults is not None else ("", "")
    by_id = {
        s.get(W + "styleId", ""): s
        for s in styles.findall(W + "style")
        if s.get(W + "type") == "paragraph"
    }
    result = {}
    for key, style in by_id.items():
        chain = []
        while style is not None and style not in chain:
            chain.append(style)
            style = by_id.get(_value(style, "basedOn") or "")
        font = base
        for parent in reversed(chain):
            font = _font(parent, font)
        result[key] = font
        if by_id[key].get(W + "default") in {"1", "true"}:
            result[""] = font
    result.setdefault("", base)
    return result


def text_runs(paragraph: Element) -> list[Element]:
    return [
        run
        for run in paragraph.findall(W + "r")
        if any((t.text or "").strip() for t in run.findall(W + "t"))
    ]


def inspect_layout(
    document: Element,
    styles: Element,
    texts: list[str],
    headings: list[str | None],
    references: set[str],
) -> LayoutReport:
    fonts = _paragraph_fonts(styles)
    protected_styles = {
        s.get(W + "styleId")
        for s in styles.findall(W + "style")
        if re.search(
            r"heading|заголов|toc |оглавлен|подпис|caption|картинк|title",
            _value(s, "name") or "",
            re.I,
        )
        or s.find(W + "pPr/" + W + "outlineLvl") is not None
    }
    titles = [title.casefold() for title in texts]
    paragraphs = document.findall(W + "body/" + W + "p")
    start = next((i for i, t in enumerate(titles) if t == "введение"), None)
    if start is None:
        start = next((i for i, t in enumerate(titles) if re.match(r"глава\s+\d+", t)), None)
    checked = 0
    candidates, mixed = [], []
    if start is not None:
        for i in range(start + 1, len(paragraphs)):
            p, title = paragraphs[i], titles[i]
            if title in references or re.fullmatch(r"приложени[ея](?: [а-яa-z0-9])?", title):
                break
            if not title or headings[i] or CAPTION.match(title) or texts[i].isupper():
                continue
            if any(n.tag in SPECIAL or n.tag.endswith("}oMath") for n in p.iter()):
                continue
            props = p.find(W + "pPr")
            key = _value(props, "pStyle") if props is not None else None
            if key in protected_styles or p.find(W + "pPr/" + W + "outlineLvl") is not None:
                continue
            inherited = fonts.get(key or "", fonts[""])
            found = {_font(run, inherited) for run in text_runs(p)}
            if not found:
                continue
            checked += 1
            if len(found) > 1:
                mixed.append(i + 1)
            elif TARGET not in found:
                candidates.append(i + 1)
    cover = []
    if (
        len(titles) > 18 and titles[1] == "белорусский государственный университет"
        and titles[3] == "кафедра интеллектуальных систем"
        and titles[7] == "дипломная работа" and titles[10] == "допущена к защите"
        and titles[15].startswith("минск,") and titles[18] == "содержание"
    ):
        for index, paragraph in enumerate(paragraphs[:18]):
            target = (TARGET[0], "32" if index == 6 else "28")
            if any(_font(run, fonts[""]) != target for run in text_runs(paragraph)):
                cover.append(index + 1)
    breaks = sum(b.get(W + "type") == "page" for b in document.iter(W + "br"))
    return LayoutReport(
        start is not None,
        checked,
        candidates,
        mixed,
        breaks,
        len(list(document.iter(W + "sectPr"))),
        cover,
    )
