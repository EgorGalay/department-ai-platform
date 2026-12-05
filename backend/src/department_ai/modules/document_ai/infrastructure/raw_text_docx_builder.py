from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"
WORD = f"{{{WORD_NS}}}"


class RawTextDocxBuilder:
    """Build a small Word document from text and the thesis cover details."""

    def build(
        self,
        text: str,
        title: str,
        student_name: str = "",
        group_name: str = "",
        supervisor_name: str = "",
    ) -> bytes:
        for value in (text, title, student_name, group_name, supervisor_name):
            if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
                raise ValueError(
                    "Текст содержит недопустимые символы. Скопируйте его без форматирования"
                )
        ElementTree.register_namespace("w", WORD_NS)
        ElementTree.register_namespace("r", REL_NS)
        document = ElementTree.Element(f"{WORD}document")
        body = ElementTree.SubElement(document, f"{WORD}body")

        cover = ElementTree.parse(Path(__file__).with_name("thesis_cover.xml")).getroot()
        replacements = {
            "[ФАМИЛИЯ Имя Отчество студента]": (
                (student_name.strip() or "[ФИО студента]")
                + (f", группа {group_name.strip()}" if group_name.strip() else "")
            ),
            "[НАЗВАНИЕ ДИПЛОМНОЙ РАБОТЫ]": title.strip(),
            "[Научный руководитель: должность, учёная степень]": "Научный руководитель:",
            "[Ф. И. О. научного руководителя]": supervisor_name.strip() or "[ФИО руководителя]",
            "[Минск, 20__]": f"Минск, {datetime.now().year}",
        }
        for paragraph in cover:
            for run in list(paragraph.findall(f"{WORD}r")):
                if run.find(f"{WORD}br") is not None:
                    paragraph.remove(run)
            nodes = list(paragraph.iter(f"{WORD}t"))
            original = "".join(node.text or "" for node in nodes)
            if original in replacements and nodes:
                nodes[0].text = replacements[original]
                for node in nodes[1:]:
                    node.text = ""
            body.append(paragraph)
        self._add_page_break(body)
        self._add_paragraph(body, "Содержание", alignment="center", bold=True)
        contents = ElementTree.SubElement(body, f"{WORD}p")
        field = ElementTree.SubElement(
            contents, f"{WORD}fldSimple", {f"{WORD}instr": r'TOC \"1-3\"'}
        )
        field.set(f"{WORD}instr", r'TOC \o "1-3" \h \z \u')
        run = ElementTree.SubElement(field, f"{WORD}r")
        ElementTree.SubElement(run, f"{WORD}t").text = "Обновите оглавление в Word: Ctrl+A, F9."
        self._add_page_break(body)
        for line in text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n"):
            self._add_paragraph(body, line.strip(), body_text=True)

        self._add_page_settings(body)
        return self._package(document)

    @staticmethod
    def _add_paragraph(
        parent: ElementTree.Element,
        text: str,
        alignment: str = "both",
        bold: bool = False,
        body_text: bool = False,
        space_before: int = 0,
    ) -> None:
        paragraph = ElementTree.SubElement(parent, f"{WORD}p")
        properties = ElementTree.SubElement(paragraph, f"{WORD}pPr")
        spacing = ElementTree.SubElement(properties, f"{WORD}spacing")
        spacing.set(f"{WORD}before", str(space_before))
        spacing.set(f"{WORD}after", "0")
        spacing.set(f"{WORD}line", "360")
        spacing.set(f"{WORD}lineRule", "auto")
        if body_text:
            indentation = ElementTree.SubElement(properties, f"{WORD}ind")
            indentation.set(f"{WORD}firstLine", "709")
        justification = ElementTree.SubElement(properties, f"{WORD}jc")
        justification.set(f"{WORD}val", alignment)

        run = ElementTree.SubElement(paragraph, f"{WORD}r")
        run_properties = ElementTree.SubElement(run, f"{WORD}rPr")
        fonts = ElementTree.SubElement(run_properties, f"{WORD}rFonts")
        for script in ("ascii", "hAnsi", "eastAsia", "cs"):
            fonts.set(f"{WORD}{script}", "Times New Roman")
        ElementTree.SubElement(run_properties, f"{WORD}sz", {f"{WORD}val": "28"})
        ElementTree.SubElement(run_properties, f"{WORD}szCs", {f"{WORD}val": "28"})
        if bold:
            ElementTree.SubElement(run_properties, f"{WORD}b")

        text_node = ElementTree.SubElement(run, f"{WORD}t")
        if text != text.strip():
            text_node.set(f"{{{XML_NS}}}space", "preserve")
        text_node.text = text

    @staticmethod
    def _add_page_break(parent: ElementTree.Element) -> None:
        paragraph = ElementTree.SubElement(parent, f"{WORD}p")
        run = ElementTree.SubElement(paragraph, f"{WORD}r")
        ElementTree.SubElement(run, f"{WORD}br", {f"{WORD}type": "page"})

    @staticmethod
    def _add_page_settings(body: ElementTree.Element) -> None:
        section = ElementTree.SubElement(body, f"{WORD}sectPr")
        ElementTree.SubElement(
            section, f"{WORD}footerReference",
            {f"{WORD}type": "default", f"{{{REL_NS}}}id": "rId2"},
        )
        ElementTree.SubElement(
            section,
            f"{WORD}pgSz",
            {f"{WORD}w": "11906", f"{WORD}h": "16838"},
        )
        ElementTree.SubElement(
            section,
            f"{WORD}pgMar",
            {
                f"{WORD}top": "1134",
                f"{WORD}bottom": "1134",
                f"{WORD}left": "1701",
                f"{WORD}right": "567",
                f"{WORD}header": "709",
                f"{WORD}footer": "709",
            },
        )

        ElementTree.SubElement(section, f"{WORD}titlePg")

    @staticmethod
    def _package(document: ElementTree.Element) -> bytes:
        content_types = ElementTree.Element(
            f"{{{CONTENT_TYPES_NS}}}Types",
        )
        ElementTree.SubElement(
            content_types,
            f"{{{CONTENT_TYPES_NS}}}Default",
            {
                "Extension": "rels",
                "ContentType": "application/vnd.openxmlformats-package.relationships+xml",
            },
        )
        ElementTree.SubElement(
            content_types,
            f"{{{CONTENT_TYPES_NS}}}Default",
            {"Extension": "xml", "ContentType": "application/xml"},
        )
        ElementTree.SubElement(
            content_types,
            f"{{{CONTENT_TYPES_NS}}}Override",
            {
                "PartName": "/word/document.xml",
                "ContentType": (
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
                ),
            },
        )
        ElementTree.SubElement(
            content_types,
            f"{{{CONTENT_TYPES_NS}}}Override",
            {
                "PartName": "/word/styles.xml",
                "ContentType": (
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
                ),
            },
        )

        for part, kind in (("footer1.xml", "footer"), ("settings.xml", "settings")):
            ElementTree.SubElement(
                content_types, f"{{{CONTENT_TYPES_NS}}}Override",
                {"PartName": f"/word/{part}", "ContentType":
                 f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml"},
            )

        root_relationships = ElementTree.Element(f"{{{PKG_REL_NS}}}Relationships")
        ElementTree.SubElement(
            root_relationships,
            f"{{{PKG_REL_NS}}}Relationship",
            {
                "Id": "rId1",
                "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                "Target": "word/document.xml",
            },
        )
        document_relationships = ElementTree.Element(f"{{{PKG_REL_NS}}}Relationships")
        ElementTree.SubElement(
            document_relationships,
            f"{{{PKG_REL_NS}}}Relationship",
            {
                "Id": "rId1",
                "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
                "Target": "styles.xml",
            },
        )

        for relation_id, part, kind in (
            ("rId2", "footer1.xml", "footer"), ("rId3", "settings.xml", "settings")
        ):
            ElementTree.SubElement(
                document_relationships, f"{{{PKG_REL_NS}}}Relationship",
                {"Id": relation_id, "Type": f"{REL_NS}/{kind}", "Target": part},
            )
        footer = ElementTree.Element(f"{WORD}ftr")
        paragraph = ElementTree.SubElement(footer, f"{WORD}p")
        properties = ElementTree.SubElement(paragraph, f"{WORD}pPr")
        ElementTree.SubElement(properties, f"{WORD}jc", {f"{WORD}val": "center"})
        field = ElementTree.SubElement(paragraph, f"{WORD}fldSimple", {f"{WORD}instr": "PAGE"})
        run = ElementTree.SubElement(field, f"{WORD}r")
        ElementTree.SubElement(run, f"{WORD}t").text = "1"
        settings = ElementTree.Element(f"{WORD}settings")
        ElementTree.SubElement(settings, f"{WORD}updateFields", {f"{WORD}val": "true"})

        styles = ElementTree.Element(f"{WORD}styles")
        normal = ElementTree.SubElement(
            styles,
            f"{WORD}style",
            {f"{WORD}type": "paragraph", f"{WORD}default": "1", f"{WORD}styleId": "Normal"},
        )
        ElementTree.SubElement(normal, f"{WORD}name", {f"{WORD}val": "Normal"})

        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            parts = {
                "[Content_Types].xml": content_types,
                "_rels/.rels": root_relationships,
                "word/document.xml": document,
                "word/_rels/document.xml.rels": document_relationships,
                "word/styles.xml": styles,
                "word/footer1.xml": footer,
                "word/settings.xml": settings,
            }
            for name, element in parts.items():
                archive.writestr(
                    name,
                    ElementTree.tostring(element, encoding="utf-8", xml_declaration=True),
                )
        return output.getvalue()
