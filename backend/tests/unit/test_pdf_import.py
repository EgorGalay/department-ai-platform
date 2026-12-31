from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from department_ai.bootstrap import create_app
from department_ai.infrastructure.database.session import get_db_session
from department_ai.infrastructure.file_storage.pdf_text import read_pdf
from department_ai.modules.identity.presentation.dependencies import get_current_user
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService


def pdf(text=None, password=None):
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    if text:
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 50 780 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = stream
    if password:
        writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"other", "заголовка"),
        (b"%PDF-1.7 broken", "прочитать"),
        (pdf(), "OCR"),
        (pdf(password="test"), "пароля"),
    ],
)
def test_pdf_rejection(content, message):
    with pytest.raises(ValueError, match=message):
        read_pdf(content)


def test_pdf_import_and_index(monkeypatch):
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    session = Mock()
    session.get.return_value = SimpleNamespace(role="teacher")

    def save(doc):
        doc.id = uuid4()
        doc.created_at = datetime.now(UTC)

    session.add.side_effect = save
    app.dependency_overrides[get_db_session] = lambda: session
    index = Mock()
    monkeypatch.setattr(KnowledgeService, "index_document", index)
    text = "Vector algebra and geometry."
    files = {"file": ("lecture.PDF", pdf(text), "application/pdf")}
    with TestClient(app) as client:
        result = client.post("/api/v1/documents/format-text", files=files, data={"title": "Тема"})
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            assert text in archive.read("word/document.xml").decode()
        url = f"/api/v1/knowledge/{uuid4()}/documents"
        lecture = client.post(url, files=files, data={"subject": "АГ"})
        assert lecture.status_code == 201
        assert index.call_args.args[-1] == [text]
        invalid = client.post(url, files={"file": ("scan.pdf", pdf())}, data={"subject": "АГ"})
        assert invalid.status_code == 422
        index.assert_called_once()


def test_pdf_body_keeps_numbers_and_removes_recognized_generated_pages():
    from department_ai.modules.document_ai.infrastructure.pdf_body import thesis_body

    cover = (
        "Белорусский государственный университет\nКафедра интеллектуальных систем\n"
        "Научный руководитель\nДопущена к защите\nМинск, 2026"
    )
    contents = "2\nСодержание\nОбновите оглавление в Word: Ctrl+A, F9."
    body = "3\nВведение\n47\nМаяк\f4\nЗаключение\n83"
    assert thesis_body(f"{cover}\f{contents}\f{body}") == "Введение\n47\nМаяк\n\nЗаключение\n83"
    assert (
        thesis_body("Титул\f2\nСодержание\f3\nВведение") == "Титул\n\n2\nСодержание\n\n3\nВведение"
    )
