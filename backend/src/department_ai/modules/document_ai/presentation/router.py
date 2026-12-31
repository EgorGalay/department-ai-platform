from io import BytesIO
from typing import Annotated
from urllib.parse import quote
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse

from department_ai.api.v1.file_processing import file_processing_slot
from department_ai.infrastructure.file_storage.pdf_text import read_pdf
from department_ai.modules.document_ai.infrastructure.docx_formatter import (
    DocxFormatter,
    FormattingResult,
)
from department_ai.modules.document_ai.infrastructure.pdf_body import thesis_body
from department_ai.modules.document_ai.infrastructure.raw_text_docx_builder import (
    RawTextDocxBuilder,
)
from department_ai.modules.identity.presentation.dependencies import CurrentUser

router = APIRouter(prefix="/documents", tags=["Document Formatting"])
MAX_DOCUMENT_SIZE = 25 * 1024 * 1024
MAX_TEXT_SIZE = 5 * 1024 * 1024


@router.post("/format")
def format_document(
    current_user: CurrentUser,
    _slot: Annotated[None, Depends(file_processing_slot)],
    file: Annotated[UploadFile, File()],
) -> StreamingResponse:
    filename, result = _read_word(file, inspect_only=False)
    return _docx_download(result, f"{filename[:-5] or 'document'}_formatted.docx")


@router.post("/inspect")
def inspect_document(
    current_user: CurrentUser,
    _slot: Annotated[None, Depends(file_processing_slot)],
    file: Annotated[UploadFile, File()],
) -> dict[str, object]:
    _, result = _read_word(file, inspect_only=True)
    return {
        "layout": result.layout,
        "missing": result.missing_sections,
        "headings": result.headings_detected,
    }


def _read_word(file: UploadFile, *, inspect_only: bool) -> tuple[str, FormattingResult]:
    filename = (file.filename or "document.docx").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename.lower().endswith(".docx"):
        file.file.close()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пока поддерживаются документы Word в формате .docx",
        )

    content = file.file.read(MAX_DOCUMENT_SIZE + 1)
    file.file.close()
    if len(content) > MAX_DOCUMENT_SIZE:
        raise HTTPException(status_code=413, detail="Размер файла превышает 25 МБ")

    try:
        result = DocxFormatter().format(content, inspect_only=inspect_only)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (BadZipFile, ParseError, KeyError, RuntimeError, NotImplementedError) as error:
        raise HTTPException(
            status_code=422,
            detail="Не удалось прочитать документ. Проверьте, что это корректный файл .docx.",
        ) from error

    return filename, result


@router.post("/format-text")
def format_raw_text(
    current_user: CurrentUser,
    _slot: Annotated[None, Depends(file_processing_slot)],
    title: Annotated[str, Form(min_length=1, max_length=250)],
    text: Annotated[str | None, Form()] = None,
    student_name: Annotated[str | None, Form(max_length=150)] = None,
    group_name: Annotated[str | None, Form(max_length=80)] = None,
    supervisor_name: Annotated[str | None, Form(max_length=200)] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> StreamingResponse:
    if file is not None and text and text.strip():
        raise HTTPException(
            status_code=400, detail="Вставьте текст или выберите файл .txt или .pdf"
        )

    if file is not None:
        filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        pdf = filename.lower().endswith(".pdf")
        limit = MAX_DOCUMENT_SIZE if pdf else MAX_TEXT_SIZE
        try:
            if not pdf and not filename.lower().endswith(".txt"):
                raise HTTPException(status_code=400, detail="Поддерживаются файлы .txt и .pdf")
            content = file.file.read(limit + 1)
        finally:
            file.file.close()
        if len(content) > limit:
            raise HTTPException(status_code=413, detail=f"Файл превышает {limit // 1024**2} МБ")
        try:
            if pdf:
                raw_text = thesis_body(read_pdf(content, separate_pages=True))
            else:
                try:
                    raw_text = content.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raw_text = content.decode("cp1251")
        except UnicodeDecodeError as error:
            raise HTTPException(status_code=422, detail="Не удалось прочитать файл") from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    else:
        raw_text = text or ""
        if len(raw_text.encode("utf-8")) > MAX_TEXT_SIZE:
            raise HTTPException(status_code=413, detail="Размер текста превышает 5 МБ")

    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="Добавьте текст работы")
    title = title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Укажите тему работы")

    try:
        source_document = RawTextDocxBuilder().build(
            text=raw_text,
            title=title,
            student_name=student_name or "",
            group_name=group_name or "",
            supervisor_name=supervisor_name or "",
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    result = DocxFormatter().format(source_document, preserve_layout=False)
    return _docx_download(result, "diploma_formatted.docx")


def _docx_download(content: FormattingResult, filename: str) -> StreamingResponse:
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "X-Formatting-Report": (
            f"paragraphs={content.paragraphs_processed};headings={content.headings_detected};"
            f"missing={','.join(content.missing_sections)}"
        ),
    }
    return StreamingResponse(
        BytesIO(content.content),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers,
    )
