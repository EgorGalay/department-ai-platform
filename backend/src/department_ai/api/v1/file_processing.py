from collections.abc import Iterator
from threading import BoundedSemaphore

from fastapi import HTTPException

# Each Uvicorn process has its own budget for unpacking and indexing large files.
_slots = BoundedSemaphore(2)


def file_processing_slot() -> Iterator[None]:
    if not _slots.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Обработка документов занята. Повторите попытку через несколько секунд.",
            headers={"Retry-After": "5"},
        )
    try:
        yield
    finally:
        _slots.release()
