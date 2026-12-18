import json
import logging
from dataclasses import dataclass
from typing import Literal
from urllib.error import HTTPError
from urllib.request import urlopen

from department_ai.core.config.settings import Settings
from department_ai.modules.knowledge.infrastructure.service import COLLECTION

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Check:
    name: str
    status: Literal["ok", "warning", "error"]
    detail: str


def _read(url: str) -> dict:
    with urlopen(url, timeout=3) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Invalid response")
    return result


def _models(settings: Settings) -> list[Check]:
    try:
        models = _read(f"{settings.ollama_base_url.rstrip('/')}/api/tags")["models"]
        if not isinstance(models, list):
            raise ValueError("Invalid model list")
        names = {item["name"] for item in models}
    except (OSError, ValueError, KeyError, TypeError) as error:
        logger.warning("Ollama inventory failed: %s", type(error).__name__)
        return [Check("Ollama", "error", "Проверьте доступность Ollama и адрес в настройках.")]

    checks = []
    for label, model in [
        ("Модель чата", settings.ollama_model),
        ("Модель эмбеддингов", settings.embedding_model),
    ]:
        tag = model if ":" in model.split("/")[-1] else f"{model}:latest"
        if tag in names or model in names:
            checks.append(Check(label, "ok", f"{model} установлена"))
        else:
            checks.append(Check(label, "error", f"Установите {model} или измените настройки."))
    return checks


def _collection(settings: Settings) -> Check:
    try:
        url = f"{settings.qdrant_url.rstrip('/')}/collections/{COLLECTION}"
        result = _read(url)["result"]
        size = result["config"]["params"]["vectors"]["size"]
        state = result["status"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        if isinstance(error, HTTPError) and error.code == 404:
            return Check("Qdrant", "warning", "Коллекция пока не создана. Проверьте индексацию.")
        logger.warning("Qdrant diagnostics failed: %s", type(error).__name__)
        return Check("Qdrant", "error", "Не удалось получить параметры коллекции.")
    if size != settings.embedding_dimensions:
        return Check(
            "Qdrant",
            "error",
            f"Размерность индекса {size}, в настройках {settings.embedding_dimensions}. "
            "Проверьте модель и параметры индекса.",
        )
    if state != "green":
        return Check(
            "Qdrant",
            "warning" if state == "yellow" else "error",
            "Коллекция не в штатном состоянии. Проверьте журнал Qdrant.",
        )
    return Check("Qdrant", "ok", f"Коллекция доступна, размерность {size}")


def diagnostics(settings: Settings) -> list[Check]:
    if settings.offline_mode:
        return [Check("SQLite", "ok", "Автономный режим. Внешние сервисы отключены.")]
    return [*_models(settings), _collection(settings)]
