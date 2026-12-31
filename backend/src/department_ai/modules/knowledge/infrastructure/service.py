import json
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from sqlalchemy import select
from sqlalchemy.orm import Session

from department_ai.core.config.settings import Settings
from department_ai.infrastructure.file_storage.pdf_text import read_pdf
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument

COLLECTION = "department_knowledge"
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 160


def rank_definitions(query: str, points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer explicit mentions for definitions, keeping vector order within ties."""
    question = query.casefold().replace("ё", "е").strip()
    match = re.fullmatch(r"что такое ([\w -]+)[?.!]*", question)
    if not match:
        return points
    concept = match[1].strip()
    is_cnn = concept in {"сверточная нейронная сеть", "cnn", "сверточная сеть"}
    if is_cnn:
        pattern = r"\b(?:cnn|сверточн\w* (?:нейронн\w* )?сет\w*|convolutional neural networks?)\b"
    else:
        pattern = rf"\b{re.escape(concept)}\b"
    explicit = []
    for point in points:
        text = point["payload"]["text"].casefold().replace("ё", "е")
        if re.search(pattern, text):
            explicit.append(point)
    return explicit if is_cnn or explicit else points


class KnowledgeService:
    def __init__(self, settings: Settings, session: Session | None = None) -> None:
        self.session = session
        self.settings = settings
        self.qdrant_url = settings.qdrant_url.rstrip("/")

    def read_lecture(self, filename: str, content: bytes) -> str:
        match Path(filename).suffix.lower():
            case ".doc":
                return self.read_doc(content)
            case ".docx":
                return self.read_docx(content)
            case ".pdf":
                return read_pdf(content)
            case _:
                raise ValueError("Поддерживаются файлы .doc, .docx и .pdf")

    @staticmethod
    def read_docx(content: bytes) -> str:
        try:
            with ZipFile(BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                    raise ValueError("Распакованный документ превышает 100 МБ")
                root = ElementTree.fromstring(archive.read("word/document.xml"))
                ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                return "\n".join(
                    "".join(node.text or "" for node in paragraph.findall(".//w:t", ns))
                    for paragraph in root.findall(".//w:p", ns)
                ).strip()
        except (BadZipFile, KeyError, ElementTree.ParseError) as error:
            raise ValueError("Не удалось прочитать .docx. Проверьте файл Word") from error

    def read_doc(self, content: bytes) -> str:
        executable = shutil.which("antiword")
        if executable is None:
            if sys.platform == "win32":
                return self._read_doc_with_word(content)
            raise RuntimeError("Не найден antiword; в серверном Docker-образе он установлен")
        result = subprocess.run(
            [executable, "-"], input=content, capture_output=True, check=False, timeout=60
        )
        if result.returncode != 0:
            raise ValueError("Не удалось прочитать файл .doc")
        return result.stdout.decode("utf-8", errors="replace").strip()

    @staticmethod
    def _read_doc_with_word(content: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".doc", delete=False) as source:
            source.write(content)
            source_path = source.name
        try:
            escaped_path = source_path.replace("'", "''")
            command = (
                "$ErrorActionPreference='Stop'; "
                "$word=New-Object -ComObject Word.Application; "
                "$word.Visible=$false; $doc=$null; "
                "try { "
                "$word.AutomationSecurity=3; "
                f"$doc=$word.Documents.Open('{escaped_path}', $false, $true); "
                "$text=$doc.Content.Text; "
                "[Console]::Out.Write([Convert]::ToBase64String("
                "[Text.Encoding]::UTF8.GetBytes($text))) "
                "} finally { "
                "if ($doc -ne $null) { $doc.Close($false) }; $word.Quit() "
                "}"
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True,
                check=False,
                text=True,
                timeout=120,
            )
            if result.returncode != 0:
                detail = result.stderr.strip().splitlines()
                message = detail[-1] if detail else "неизвестная ошибка"
                raise ValueError(f"Microsoft Word не смог прочитать файл .doc: {message}")
            import base64

            return base64.b64decode(result.stdout).decode("utf-8").strip()
        finally:
            Path(source_path).unlink(missing_ok=True)

    def split_text(self, text: str) -> list[str]:
        normalized = " ".join(text.split())
        offset = 0
        chunks = []
        while len(normalized) - offset > CHUNK_SIZE:
            window = normalized[offset : offset + CHUNK_SIZE + 1]
            boundaries = [m.end() for m in re.finditer(r"[.!?]\s", window)]
            end = max((i for i in boundaries if CHUNK_SIZE // 2 <= i <= CHUNK_SIZE), default=0)
            if not end:
                end = window.rfind(" ", CHUNK_SIZE // 2, CHUNK_SIZE + 1)
            if end <= 0:
                end = CHUNK_SIZE
            chunks.append(window[:end].strip())
            # Overlap only on complete sentences, or words in a long sentence.
            start = next((i for i in boundaries if end - CHUNK_OVERLAP <= i < end), end)
            if start == end and end not in boundaries:
                space = window.find(" ", end - CHUNK_OVERLAP, end)
                if space >= 0:
                    start = space + 1
            offset += start
        if offset < len(normalized):
            chunks.append(normalized[offset:])
        return chunks

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        payload = json.dumps(
            {"model": self.settings.embedding_model, "input": list(texts)}
        ).encode()
        result = self._request(f"{self.settings.ollama_base_url.rstrip('/')}/api/embed", payload)
        vectors = result.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise RuntimeError("Ollama returned an invalid embeddings response")
        return vectors

    def ensure_collection(self) -> None:
        try:
            self._request(f"{self.qdrant_url}/collections/{COLLECTION}")
        except HTTPError as error:
            if error.code != 404:
                raise
            payload = json.dumps(
                {
                    "vectors": {
                        "size": self.settings.embedding_dimensions,
                        "distance": "Cosine",
                    }
                }
            ).encode()
            try:
                self._request(f"{self.qdrant_url}/collections/{COLLECTION}", payload, "PUT")
            except HTTPError as conflict:
                if conflict.code != 409:
                    raise
                # A concurrent request may have created the collection first.
                self._request(f"{self.qdrant_url}/collections/{COLLECTION}")

    def index_document(
        self,
        document_id: uuid.UUID,
        organization_id: uuid.UUID,
        filename: str,
        subject: str,
        chunks: Sequence[str],
    ) -> None:
        self.ensure_collection()
        for start in range(0, len(chunks), 32):
            batch = chunks[start : start + 32]
            vectors = self.embed(batch)
            points = [
                {
                    "id": str(uuid.uuid5(document_id, str(start + index))),
                    "vector": vector,
                    "payload": {
                        "organization_id": str(organization_id),
                        "document_id": str(document_id),
                        "filename": filename,
                        "subject": subject,
                        "chunk_index": start + index + 1,
                        "text": chunk,
                    },
                }
                for index, (chunk, vector) in enumerate(zip(batch, vectors, strict=True))
            ]
            self._request(
                f"{self.qdrant_url}/collections/{COLLECTION}/points?wait=true",
                json.dumps({"points": points}, ensure_ascii=False).encode(),
                "PUT",
            )

    def delete_document(self, organization_id: uuid.UUID, document_id: uuid.UUID) -> None:
        payload = json.dumps({"filter": {"must": [
            {"key": "organization_id", "match": {"value": str(organization_id)}},
            {"key": "document_id", "match": {"value": str(document_id)}},
        ]}}).encode()
        try:
            self._request(
                f"{self.qdrant_url}/collections/{COLLECTION}/points/delete?wait=true",
                payload, "POST",
            )
        except HTTPError as error:
            if error.code != 404:
                raise

    def search(
        self, organization_id: uuid.UUID, query: str, subject: str | None = None
    ) -> list[dict[str, object]]:
        points = self.search_vector(organization_id, self.embed([query])[0], subject)
        return rank_definitions(query, points)[:5]

    def search_documents(
        self, organization_id: uuid.UUID, topic: str, document_ids: list[uuid.UUID]
    ) -> list[list[dict[str, object]]]:
        vector = self.embed([topic])[0]
        return [
            self.search_vector(organization_id, vector, document_id=doc)
            for doc in document_ids
        ]

    def search_vector(
        self, organization_id: uuid.UUID, vector: list[float],
        subject: str | None = None, *, document_id: uuid.UUID | None = None,
    ) -> list[dict[str, object]]:
        self.ensure_collection()

        conditions: list[dict[str, Any]] = [
            {"key": "organization_id", "match": {"value": str(organization_id)}}
        ]
        if document_id:
            # The workshop checks the selected document and membership before retrieval.
            conditions.append({"key": "document_id", "match": {"value": str(document_id)}})
        elif self.session is not None:
            # PostgreSQL is authoritative even during a partial Qdrant upload.
            query = select(KnowledgeDocument.id).where(
                KnowledgeDocument.organization_id == organization_id
            )
            if subject:
                query = query.where(KnowledgeDocument.subject == subject)
            ids = [str(item) for item in self.session.scalars(query)]
            if not ids:
                return []
            conditions.append({"key": "document_id", "match": {"any": ids}})
        if subject:
            conditions.append({"key": "subject", "match": {"value": subject}})
        payload = json.dumps(
            {
                "query": vector,
                "filter": {"must": conditions},
                "limit": 10,
                "with_payload": True,
            }
        ).encode()
        result = self._request(
            f"{self.qdrant_url}/collections/{COLLECTION}/points/query", payload, "POST"
        )
        result_data = result.get("result")
        points = result_data.get("points") if isinstance(result_data, dict) else None
        if not isinstance(points, list):
            raise RuntimeError("Invalid search response from Qdrant")
        relevant_points: list[dict[str, object]] = []
        for point in points:
            if not isinstance(point, dict) or not isinstance(point.get("payload"), dict):
                raise RuntimeError("Invalid search point from Qdrant")
            score = point.get("score")
            if not isinstance(score, (int, float)):
                raise RuntimeError("Missing similarity score from Qdrant")
            if score >= self.settings.rag_min_score:
                relevant_points.append(point)
        return relevant_points[:5] if document_id else relevant_points

    @staticmethod
    def _request(url: str, data: bytes | None = None, method: str | None = None) -> dict[str, Any]:
        request = Request(url, data=data, method=method)
        with urlopen(request, timeout=180) as response:
            result: Any = json.loads(response.read())
            if not isinstance(result, dict):
                raise RuntimeError("Service returned an invalid JSON response")
            return result
