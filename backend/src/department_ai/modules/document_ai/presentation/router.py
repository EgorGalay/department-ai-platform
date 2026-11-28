from io import BytesIO
from typing import Annotated
from urllib.parse import quote
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse

from department_ai.modules.document_ai.infrastructure.docx_formatter import DocxFormatter
from department_ai.modules.identity.presentation.dependencies import CurrentUser

router = APIRouter(prefix="/documents", tags=["Document Formatting"])
MAX_DOCUMENT_SIZE = 25 * 1024 * 1024


@router.post("/format")
async def format_document(
    current_user: CurrentUser,
    file: Annotated[UploadFile, File()],
) -> StreamingResponse:
    filename = (file.filename or "document.docx").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename.lower().endswith(".docx"):
        await file.close()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пока поддерживаются документы Word в формате .docx",
        )

    content = await file.read(MAX_DOCUMENT_SIZE + 1)
    await file.close()
    if len(content) > MAX_DOCUMENT_SIZE:
        raise HTTPException(status_code=413, detail="Размер файла превышает 25 МБ")

    try:
        result = DocxFormatter().format(content)
    except (BadZipFile, ParseError, KeyError, ValueError) as error:
        raise HTTPException(
            status_code=422,
            detail="Не удалось прочитать документ. Проверьте, что это корректный файл .docx.",
        ) from error

    stem = filename[:-5] or "document"
    download_name = f"{stem}_formatted.docx"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(download_name)}",
        "X-Formatting-Report": (
            f"paragraphs={result.paragraphs_processed};headings={result.headings_detected}"
        ),
    }
    return StreamingResponse(
        BytesIO(result.content),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=headers,
    )
