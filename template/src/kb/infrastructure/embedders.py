"""Embedding models. `HashEmbedder` is deterministic and offline (development, CI, eval baselines);
`OpenAICompatibleEmbedder` calls any /v1/embeddings endpoint (OpenAI, Ollama, vLLM, TEI)."""

import hashlib
import math
import re
from collections.abc import Sequence

import httpx

from kb.application.ports import EmbeddingSpace
from kb.domain.text import normalize_label

_WORD = re.compile(r"\w+")


class HashEmbedder:
    """Feature hashing of words and character trigrams: lexical similarity, no semantics. Good enough to
    exercise the vector path deterministically; use a real model in production."""

    def __init__(self, space: EmbeddingSpace) -> None:
        self._space = space

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._space.dimensions
        for word in _WORD.findall(normalize_label(text)):
            features = [word] + [f"#{word[i : i + 3]}" for i in range(max(1, len(word) - 2))]
            for feature in features:
                digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "little") % len(vector)
                vector[index] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


class OpenAICompatibleEmbedder:
    def __init__(self, space: EmbeddingSpace, base_url: str, api_key: str, client: httpx.Client | None = None) -> None:
        self._space = space
        self._client = client or httpx.Client(base_url=base_url.rstrip("/"), timeout=60.0)
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        response = self._client.post(
            "/embeddings",
            json={"model": self._space.model, "input": list(texts)},
            headers=self._headers,
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda item: int(item["index"]))
        vectors = [[float(v) for v in item["embedding"]] for item in data]
        if any(len(v) != self._space.dimensions for v in vectors):
            raise ValueError(f"embedding model returned a dimension other than {self._space.dimensions}")
        return vectors
