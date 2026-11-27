import json
import re
import subprocess
import uuid
from collections.abc import Sequence
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from department_ai.core.config.settings import Settings

COLLECTION = "department_knowledge"
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 160


class KnowledgeService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.qdrant_url = settings.qdrant_url.rstrip("/")

    def read_doc(self, content: bytes) -> str:
        result = subprocess.run(
            ["antiword", "-"], input=content, capture_output=True, check=False, timeout=60
        )
        if result.returncode != 0:
            raise ValueError("Не удалось прочитать файл .doc")
        return result.stdout.decode("utf-8", errors="replace").strip()

    def split_text(self, text: str) -> list[str]:
        paragraphs = [re.sub(r"\s+", " ", part).strip() for part in text.splitlines()]
        chunks: list[str] = []
        current = ""
        for paragraph in paragraphs:
            if not paragraph:
                continue
            while len(paragraph) > CHUNK_SIZE:
                if current:
                    chunks.append(current)
                    current = current[-CHUNK_OVERLAP:]
                chunks.append(paragraph[:CHUNK_SIZE])
                paragraph = paragraph[CHUNK_SIZE - CHUNK_OVERLAP :]
            if current and len(current) + len(paragraph) + 1 > CHUNK_SIZE:
                chunks.append(current)
                current = current[-CHUNK_OVERLAP:]
            current = f"{current} {paragraph}".strip()
        if current:
            chunks.append(current)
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
            self._request(f"{self.qdrant_url}/collections/{COLLECTION}", payload, "PUT")

    def index_document(
        self,
        document_id: uuid.UUID,
        organization_id: uuid.UUID,
        filename: str,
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

    def search(self, organization_id: uuid.UUID, query: str) -> list[dict[str, object]]:
        self.ensure_collection()
        vector = self.embed([query])[0]
        payload = json.dumps(
            {
                "query": vector,
                "filter": {
                    "must": [{"key": "organization_id", "match": {"value": str(organization_id)}}]
                },
                "limit": 5,
                "with_payload": True,
            }
        ).encode()
        result = self._request(
            f"{self.qdrant_url}/collections/{COLLECTION}/points/query", payload, "POST"
        )
        query_result = result.get("result")
        if not isinstance(query_result, dict):
            return []
        points = query_result.get("points")
        return points if isinstance(points, list) else []

    @staticmethod
    def _request(url: str, data: bytes | None = None, method: str | None = None) -> dict[str, Any]:
        request = Request(url, data=data, method=method)
        with urlopen(request, timeout=180) as response:
            result: Any = json.loads(response.read())
            if not isinstance(result, dict):
                raise RuntimeError("Service returned an invalid JSON response")
            return result
