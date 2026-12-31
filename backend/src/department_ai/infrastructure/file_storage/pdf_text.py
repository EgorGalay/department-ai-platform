import subprocess
import sys
from io import BytesIO
from pathlib import Path

MAX_PAGES = 400
MAX_TEXT_BYTES = 5 * 1024 * 1024


class InvalidPDF(ValueError):
    """A user-facing error raised by the PDF extractor."""


def read_pdf(content: bytes, *, separate_pages: bool = False) -> str:
    if b"%PDF-" not in content[:1024]:
        raise ValueError("Файл не содержит заголовка PDF")
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve())],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("Чтение PDF заняло слишком много времени. Разделите файл.") from error
    if result.returncode == 2:
        raise ValueError(result.stdout.decode("utf-8"))
    if result.returncode:
        raise ValueError("Не удалось прочитать PDF. Проверьте файл или разделите его.")
    text = result.stdout.decode("utf-8")
    return text if separate_pages else text.replace("\f", "\n\n")


def _extract(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(content))
    if reader.is_encrypted:
        raise InvalidPDF("Загрузите копию PDF без пароля")
    if len(reader.pages) > MAX_PAGES:
        raise InvalidPDF(f"В PDF больше {MAX_PAGES} страниц. Разделите файл.")
    pages = []
    total = 0
    for page in reader.pages:
        text = page.extract_text().strip()
        if not text:
            continue
        total += len(text.encode("utf-8")) + 2
        if total > MAX_TEXT_BYTES:
            raise InvalidPDF("Извлечённый текст превышает 5 МБ. Разделите PDF.")
        pages.append(text)
    if not pages:
        raise InvalidPDF("В PDF нет текста. Для сканов сначала выполните распознавание (OCR).")
    return "\f".join(pages)


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        limit = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    try:
        sys.stdout.buffer.write(_extract(sys.stdin.buffer.read()).encode("utf-8"))
    except InvalidPDF as error:
        sys.stdout.buffer.write(str(error).encode("utf-8"))
        sys.exit(2)
