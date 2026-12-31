from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

from department_ai.modules.document_ai.infrastructure.layout import (
    LayoutReport,
    inspect_layout,
    text_runs,
)

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WORD = f"{{{WORD_NS}}}"


@dataclass(frozen=True)
class FormattingResult:
    content: bytes
    paragraphs_processed: int
    headings_detected: int
    missing_sections: tuple[str, ...] = ()
    layout: LayoutReport | None = None


class DocxFormatter:
    """Apply the department thesis typography to an existing Word document."""

    _heading_one = re.compile(
        r"^(введение|заключение|список использованных источников|"
        r"список используемых источников|список литературы|литература|"
        r"реферат|рэферат|abstract|приложени[ея](?: [а-яёa-z0-9])?)$",
        re.IGNORECASE,
    )
    _chapter_heading = re.compile(
        r"^(?:(?i:глава\s+\d+\.?)(?:\s+.+)?|"
        r"(?i:\d+\.?\s+глава\s+\d+)|"
        r"[1-5]\.\s+[А-ЯЁ0-9\s,.:;—–()\-]{4,})$"
    )
    _heading_three = re.compile(r"^\d+\.\d+\.\d+\.?\s+\S.+$")
    _heading_two = re.compile(r"^\d+\.\d+\.?\s+\S.+$")

    def format(
        self, content: bytes, *, preserve_layout: bool = True, inspect_only: bool = False
    ) -> FormattingResult:
        with ZipFile(BytesIO(content)) as source:
            entries = source.infolist()
            if len(entries) > 5000 or sum(item.file_size for item in entries) > 100 * 1024 * 1024:
                raise ValueError("Распакованный документ превышает лимит 100 МБ или 5000 частей")
            if len({item.filename for item in entries}) != len(entries):
                raise ValueError("Документ содержит повторяющиеся части архива")
            if any(item.flag_bits & 1 for item in entries):
                raise ValueError("Документ защищён паролем. Сохраните копию без пароля")
            document_xml = source.read("word/document.xml")
            styles_xml = source.read("word/styles.xml")
            document, document_namespaces = self._parse_xml(document_xml)
            styles, styles_namespaces = self._parse_xml(styles_xml)

            paragraphs = document.findall(f"{WORD}body/{WORD}p")
            texts = [
                " ".join("".join(n.text or "" for n in p.iter(f"{WORD}t")).split())
                for p in paragraphs
            ]
            titles = {text.casefold() for text in texts}
            required = {
                "introduction": {"введение"},
                "conclusion": {"заключение"},
                "references": {
                    "список использованных источников",
                    "список используемых источников",
                    "список литературы",
                    "литература",
                },
            }
            missing = tuple(name for name, variants in required.items() if not titles & variants)
            layout = None
            if preserve_layout:
                headings = [self._detect_heading(text) for text in texts]
                headings_detected = sum(bool(value) for value in headings)
                layout = inspect_layout(
                    document,
                    styles,
                    texts,
                    headings,
                    required["references"],
                )
                if inspect_only or not (layout.candidates or layout.cover):
                    return FormattingResult(content, 0, headings_detected, missing, layout)
                for number in layout.candidates:
                    for run in text_runs(paragraphs[number - 1]):
                        self._set_run_font(run, bold=False)
                if layout.cover:
                    for index, paragraph in enumerate(paragraphs):
                        if index > 18 and not headings[index]:
                            continue
                        props = paragraph.find(f"{WORD}pPr/{WORD}rPr")
                        if props is not None:
                            self._set_font_properties(props, False)
                        for run in paragraph.findall(f"{WORD}r"):
                            self._set_run_font(run, bold=False)
                            if index == 6:
                                for size in ("sz", "szCs"):
                                    run.find(f"{WORD}rPr/{WORD}{size}").set(f"{WORD}val", "32")
                paragraphs_processed = len(layout.candidates) + len(layout.cover)
            else:
                paragraphs_processed, headings_detected = self._format_document(document, styles)
            output = BytesIO()
            with ZipFile(output, "w", compression=ZIP_DEFLATED) as destination:
                for item in source.infolist():
                    if item.filename == "word/document.xml":
                        data = self._serialize_xml(
                            document,
                            document_namespaces,
                        )
                    elif item.filename == "word/styles.xml" and not preserve_layout:
                        data = self._serialize_xml(styles, styles_namespaces)
                    else:
                        data = source.read(item.filename)
                    destination.writestr(item, data)

        return FormattingResult(
            output.getvalue(), paragraphs_processed, headings_detected, missing, layout
        )

    @classmethod
    def _parse_xml(
        cls,
        content: bytes,
    ) -> tuple[ElementTree.Element, dict[str, str]]:
        namespaces: dict[str, str] = {}
        for _, namespace in ElementTree.iterparse(BytesIO(content), events=("start-ns",)):
            prefix, uri = namespace
            normalized_prefix = prefix or ""
            namespaces[normalized_prefix] = uri
            ElementTree.register_namespace(normalized_prefix, uri)
        return ElementTree.fromstring(content), namespaces

    @staticmethod
    def _serialize_xml(
        root: ElementTree.Element,
        namespaces: dict[str, str],
    ) -> bytes:
        serialized = ElementTree.tostring(root, encoding="unicode")
        for prefix, uri in namespaces.items():
            declaration = f"xmlns:{prefix}=" if prefix else "xmlns="
            if declaration not in serialized.split(">", 1)[0]:
                root.set(declaration[:-1], uri)
        return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)

    @classmethod
    def _format_document(
        cls,
        document: ElementTree.Element,
        styles: ElementTree.Element,
    ) -> tuple[int, int]:
        cls._set_normal_style(styles)
        cls._set_heading_style(styles, "Heading1", "center")
        cls._set_heading_style(styles, "Heading2", "left")
        cls._set_heading_style(styles, "Heading3", "left")

        for section in document.iter(f"{WORD}sectPr"):
            cls._set_page_size_and_margins(section)

        body = document.find(f"{WORD}body")
        body_paragraphs = set(body.findall(f"{WORD}p")) if body is not None else set()
        processed = 0
        headings = 0
        has_introduction = any(
            " ".join("".join(n.text or "" for n in p.iter(f"{WORD}t")).split()).casefold()
            == "введение"
            for p in body_paragraphs
        )
        in_body = False
        for paragraph in document.iter(f"{WORD}p"):
            processed += 1
            text = "".join(node.text or "" for node in paragraph.iter(f"{WORD}t"))
            if paragraph not in body_paragraphs:
                continue
            if " ".join(text.split()).casefold() == "содержание":
                properties = cls._get_or_add(paragraph, f"{WORD}pPr")
                cls._get_or_add(properties, f"{WORD}pageBreakBefore").set(f"{WORD}val", "1")
                continue
            heading_style = cls._detect_heading(text)
            if heading_style:
                cls._set_paragraph_style(paragraph, heading_style)
                headings += 1
                if " ".join(text.split()).casefold() == "введение" or not has_introduction:
                    in_body = True
            elif paragraph in body_paragraphs and in_body:
                cls._format_body_paragraph(paragraph)

            if in_body or heading_style:
                for run in paragraph.iter(f"{WORD}r"):
                    cls._set_run_font(run, bold=bool(heading_style))
        return processed, headings

    @classmethod
    def _detect_heading(cls, text: str) -> str | None:
        normalized = " ".join(text.split())
        if not normalized:
            return None
        if cls._heading_one.fullmatch(normalized) or cls._chapter_heading.fullmatch(normalized):
            return "Heading1"
        if cls._heading_three.fullmatch(normalized):
            return "Heading3"
        if cls._heading_two.fullmatch(normalized):
            return "Heading2"
        return None

    @staticmethod
    def _get_or_add(parent: ElementTree.Element, tag: str) -> ElementTree.Element:
        element = parent.find(tag)
        if element is None:
            element = ElementTree.Element(tag)
            parent_name = parent.tag.rsplit("}", 1)[-1]
            element_name = tag.rsplit("}", 1)[-1]
            child_order = {
                "p": {"pPr": 0},
                "r": {"rPr": 0},
                "style": {
                    "name": 0,
                    "basedOn": 1,
                    "next": 2,
                    "link": 3,
                    "uiPriority": 4,
                    "semiHidden": 5,
                    "unhideWhenUsed": 6,
                    "qFormat": 7,
                    "locked": 8,
                    "personal": 9,
                    "personalCompose": 10,
                    "personalReply": 11,
                    "rsid": 12,
                    "pPr": 13,
                    "rPr": 14,
                },
                "pPr": {
                    "pStyle": 0,
                    "keepNext": 1,
                    "keepLines": 2,
                    "pageBreakBefore": 3,
                    "widowControl": 4,
                    "numPr": 5,
                    "pBdr": 6,
                    "shd": 7,
                    "tabs": 8,
                    "suppressAutoHyphens": 9,
                    "kinsoku": 10,
                    "wordWrap": 11,
                    "overflowPunct": 12,
                    "autoSpaceDE": 13,
                    "autoSpaceDN": 14,
                    "bidi": 15,
                    "adjustRightInd": 16,
                    "snapToGrid": 17,
                    "spacing": 18,
                    "ind": 19,
                    "contextualSpacing": 20,
                    "mirrorIndents": 21,
                    "suppressOverlap": 22,
                    "jc": 23,
                },
                "rPr": {
                    "rStyle": 0,
                    "rFonts": 1,
                    "b": 2,
                    "bCs": 3,
                    "i": 4,
                    "iCs": 5,
                    "caps": 6,
                    "smallCaps": 7,
                    "strike": 8,
                    "dstrike": 9,
                    "outline": 10,
                    "shadow": 11,
                    "emboss": 12,
                    "imprint": 13,
                    "noProof": 14,
                    "snapToGrid": 15,
                    "vanish": 16,
                    "webHidden": 17,
                    "color": 18,
                    "spacing": 19,
                    "w": 20,
                    "kern": 21,
                    "position": 22,
                    "sz": 23,
                    "szCs": 24,
                },
            }
            order = child_order.get(parent_name, {})
            new_position = order.get(element_name, len(order))
            insertion_index = len(parent)
            for index, child in enumerate(parent):
                child_position = order.get(child.tag.rsplit("}", 1)[-1], len(order))
                if child_position > new_position:
                    insertion_index = index
                    break
            parent.insert(insertion_index, element)
        return element

    @classmethod
    def _set_normal_style(cls, styles: ElementTree.Element) -> None:
        normal = next(
            (
                style
                for style in styles.findall(f"{WORD}style")
                if style.get(f"{WORD}styleId") == "Normal"
            ),
            None,
        )
        if normal is None:
            normal = ElementTree.SubElement(
                styles,
                f"{WORD}style",
                {f"{WORD}type": "paragraph", f"{WORD}styleId": "Normal"},
            )
            ElementTree.SubElement(normal, f"{WORD}name", {f"{WORD}val": "Normal"})

        cls._set_style_font(normal, bold=False)

    @classmethod
    def _set_heading_style(cls, styles: ElementTree.Element, style_id: str, alignment: str) -> None:
        style = next(
            (
                item
                for item in styles.findall(f"{WORD}style")
                if item.get(f"{WORD}styleId") == style_id
            ),
            None,
        )
        if style is None:
            style = ElementTree.SubElement(
                styles,
                f"{WORD}style",
                {f"{WORD}type": "paragraph", f"{WORD}styleId": style_id},
            )
            ElementTree.SubElement(
                style,
                f"{WORD}name",
                {f"{WORD}val": style_id.replace("Heading", "heading ")},
            )
        paragraph_properties = cls._get_or_add(style, f"{WORD}pPr")
        cls._set_spacing(paragraph_properties, first_line="0", line="360", keep_next=True)
        cls._get_or_add(paragraph_properties, f"{WORD}jc").set(f"{WORD}val", alignment)
        cls._get_or_add(paragraph_properties, f"{WORD}outlineLvl").set(
            f"{WORD}val", str(int(style_id[-1]) - 1)
        )
        cls._set_style_font(style, bold=True)

    @classmethod
    def _set_style_font(cls, style: ElementTree.Element, bold: bool) -> None:
        run_properties = cls._get_or_add(style, f"{WORD}rPr")
        cls._set_font_properties(run_properties, bold)

    @staticmethod
    def _set_spacing(
        paragraph_properties: ElementTree.Element,
        first_line: str,
        line: str,
        keep_next: bool = False,
    ) -> None:
        indentation = DocxFormatter._get_or_add(paragraph_properties, f"{WORD}ind")
        for name in (
            "left",
            "right",
            "start",
            "end",
            "firstLine",
            "hanging",
            "firstLineChars",
            "hangingChars",
            "leftChars",
            "rightChars",
        ):
            indentation.attrib.pop(f"{WORD}{name}", None)
        indentation.set(f"{WORD}firstLine", first_line)

        spacing = DocxFormatter._get_or_add(paragraph_properties, f"{WORD}spacing")
        spacing.set(f"{WORD}before", "0")
        spacing.set(f"{WORD}after", "0")
        spacing.set(f"{WORD}line", line)
        spacing.set(f"{WORD}lineRule", "auto")
        if keep_next:
            DocxFormatter._get_or_add(paragraph_properties, f"{WORD}keepNext")

    @classmethod
    def _format_body_paragraph(cls, paragraph: ElementTree.Element) -> None:
        properties = cls._get_or_add(paragraph, f"{WORD}pPr")
        cls._set_spacing(properties, first_line="709", line="360")
        cls._get_or_add(properties, f"{WORD}jc").set(f"{WORD}val", "both")

    @classmethod
    def _set_paragraph_style(cls, paragraph: ElementTree.Element, style_id: str) -> None:
        properties = cls._get_or_add(paragraph, f"{WORD}pPr")
        style = cls._get_or_add(properties, f"{WORD}pStyle")
        style.set(f"{WORD}val", style_id)
        if style_id == "Heading1":
            cls._get_or_add(properties, f"{WORD}pageBreakBefore").set(f"{WORD}val", "1")
        cls._set_spacing(properties, first_line="0", line="360", keep_next=True)
        cls._get_or_add(properties, f"{WORD}jc").set(
            f"{WORD}val", "center" if style_id == "Heading1" else "left"
        )

    @classmethod
    def _set_run_font(cls, run: ElementTree.Element, bold: bool) -> None:
        properties = cls._get_or_add(run, f"{WORD}rPr")
        cls._set_font_properties(properties, bold)

    @staticmethod
    def _set_font_properties(properties: ElementTree.Element, bold: bool) -> None:
        fonts = DocxFormatter._get_or_add(properties, f"{WORD}rFonts")
        for attribute in list(fonts.attrib):
            if attribute.endswith("Theme"):
                del fonts.attrib[attribute]
        for script in ("ascii", "hAnsi", "eastAsia", "cs"):
            fonts.set(f"{WORD}{script}", "Times New Roman")
        size = DocxFormatter._get_or_add(properties, f"{WORD}sz")
        size.set(f"{WORD}val", "28")
        complex_size = DocxFormatter._get_or_add(properties, f"{WORD}szCs")
        complex_size.set(f"{WORD}val", "28")
        if bold and properties.find(f"{WORD}b") is None:
            DocxFormatter._get_or_add(properties, f"{WORD}b")

    @staticmethod
    def _set_page_size_and_margins(section: ElementTree.Element) -> None:
        page_size = DocxFormatter._get_or_add(section, f"{WORD}pgSz")
        page_size.set(f"{WORD}w", "11906")
        page_size.set(f"{WORD}h", "16838")

        margins = DocxFormatter._get_or_add(section, f"{WORD}pgMar")
        for name, value in {
            "top": "1134",
            "bottom": "1134",
            "left": "1701",
            "right": "567",
            "header": "709",
            "footer": "709",
        }.items():
            margins.set(f"{WORD}{name}", value)
