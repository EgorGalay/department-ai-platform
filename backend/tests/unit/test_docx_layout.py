from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from fastapi.testclient import TestClient

from department_ai.bootstrap import create_app
from department_ai.modules.document_ai.infrastructure.docx_formatter import (
    WORD,
    WORD_NS,
    DocxFormatter,
)
from department_ai.modules.identity.presentation.dependencies import get_current_user

STYLES = f'''<w:styles xmlns:w="{WORD_NS}">
<w:style w:type="paragraph" w:styleId="Normal" w:default="1">
  <w:rPr><w:rFonts w:ascii="Times New Roman"/><w:sz w:val="28"/></w:rPr>
</w:style>
<w:style w:type="paragraph" w:styleId="main"><w:basedOn w:val="Normal"/></w:style>
</w:styles>'''.encode()


def document(intro="Введение"):
    small = '<w:rPr><w:rFonts w:ascii="Arial"/><w:sz w:val="20"/></w:rPr>'
    xml = f'''<w:document xmlns:w="{WORD_NS}"><w:body>
    <w:p><w:r>{small}<w:t>Титульный лист</w:t></w:r></w:p>
    <w:p><w:r><w:t>{intro}</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="main"/></w:pPr><w:r><w:t>Наследуемый шрифт.</w:t></w:r></w:p>
    <w:p><w:pPr><w:ind w:firstLine="709"/><w:spacing w:line="360"/></w:pPr>
        <w:r>{small}<w:t>Исправить шрифт.</w:t></w:r></w:p>
    <w:p><w:r>{small}<w:t>Смешанный</w:t></w:r><w:r><w:t> шрифт.</w:t></w:r></w:p>
    <w:p><w:r>{small}<w:br w:type="page"/></w:r></w:p>
    <w:p><w:r>{small}<w:t>Рисунок 1 — подпись</w:t></w:r></w:p>
    <w:tbl><w:tr><w:tc><w:p><w:r>{small}<w:t>Таблица</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    <w:p><w:r><w:t>Заключение</w:t></w:r></w:p>
    <w:p><w:r><w:t>Список используемых источников</w:t></w:r></w:p>
    <w:p><w:r>{small}<w:t>Книга</w:t></w:r></w:p>
    <w:sectPr><w:pgMar w:left="1701" w:right="851"/></w:sectPr>
    </w:body></w:document>'''
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("word/document.xml", xml.encode())
        archive.writestr("word/styles.xml", STYLES)
    return buf.getvalue()


def test_only_body_font_changes():
    content = document()
    result = DocxFormatter().format(content)
    assert result.paragraphs_processed == 1
    assert result.layout.candidates == [4]
    assert result.layout.mixed == [5]
    assert result.missing_sections == ()
    with ZipFile(BytesIO(result.content)) as output, ZipFile(BytesIO(content)) as source:
        assert output.read("word/styles.xml") == STYLES
        original = ET.fromstring(source.read("word/document.xml"))
        fixed = ET.fromstring(output.read("word/document.xml"))

        def replace_props(root):
            run = root.findall(WORD + "body/" + WORD + "p")[3].find(WORD + "r")
            props = run.find(WORD + "rPr")
            run.remove(props)
            return props

        replace_props(original)
        props = replace_props(fixed)
        assert props.find(WORD + "sz").get(WORD + "val") == "28"
        assert props.find(WORD + "rFonts").get(WORD + "ascii") == "Times New Roman"
        assert ET.tostring(original) == ET.tostring(fixed)
    assert DocxFormatter().format(result.content).content == result.content


def test_no_body_or_inspection_preserves_original_bytes():
    for intro in ("", "Неизвестный раздел"):
        data = document(intro)
        result = DocxFormatter().format(data)
        assert not result.layout.body_found
        assert result.content == data
        assert "introduction" in result.missing_sections
    data = document("Глава 1")
    review = DocxFormatter().format(data, inspect_only=True)
    assert review.content == data and review.layout.candidates == [4]


def test_inspection_endpoint_is_private_and_returns_counts():
    app = create_app()
    files = {"file": ("student.docx", document())}
    url = "/api/v1/documents/inspect"
    with TestClient(app) as client:
        assert client.post(url, files=files).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
        response = client.post(url, files=files)
        assert response.status_code == 200
        review = response.json()
        assert review["layout"]["page_breaks"] == 1
        assert review["layout"]["sections"] == 1
        assert review["layout"]["candidates"] == [4]
        assert "Исправить шрифт" not in response.text
        assert client.post(url, files={"file": ("bad.docx", b"bad")}).status_code == 422


def test_platform_cover_and_headings_repaired_without_changing_breaks():
    from xml.etree import ElementTree

    from department_ai.modules.document_ai.infrastructure.raw_text_docx_builder import (
        RawTextDocxBuilder,
    )

    formatter = DocxFormatter()
    raw = RawTextDocxBuilder().build("Введение\nТекст.\nПРИЛОЖЕНИЕ А\nПример.", "Тема")
    generated = formatter.format(raw, preserve_layout=False)
    assert generated.headings_detected == 2
    data = BytesIO()
    with ZipFile(BytesIO(generated.content)) as source, ZipFile(data, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "word/document.xml":
                root = ElementTree.fromstring(content)
                for run in root.iter(WORD + "r"):
                    props = run.find(WORD + "rPr")
                    if props is None:
                        props = ElementTree.SubElement(run, WORD + "rPr")
                    DocxFormatter._get_or_add(props, WORD + "sz").set(WORD + "val", "40")
                content = ElementTree.tostring(root)
            if name == "word/settings.xml":
                assert b"updateFields" not in content
            target.writestr(name, content)
    review = formatter.format(data.getvalue(), inspect_only=True)
    assert review.layout.cover and review.content == data.getvalue()
    fixed = formatter.format(data.getvalue())
    again = formatter.format(fixed.content, inspect_only=True)
    assert not again.layout.cover and again.layout.page_breaks == review.layout.page_breaks
    with ZipFile(BytesIO(fixed.content)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
        for heading in ("Введение", "Содержание", "ПРИЛОЖЕНИЕ А"):
            run = next(r for r in root.iter(WORD + "r") if r.findtext(WORD + "t") == heading)
            assert run.find(WORD + "rPr/" + WORD + "sz").get(WORD + "val") == "28"
