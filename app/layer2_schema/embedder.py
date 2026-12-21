"""
Embedder — Layer 2
Produces vectors for schema content and user prompts.

Two providers, chosen by EMBEDDING_PROVIDER:
  voyage  Voyage AI semantic embeddings (default, needs VOYAGE_API_KEY)
  hash    Offline hashed bag of words + character trigrams. No key, deterministic,
          weaker than real embeddings but enough to run the demo and the tests.
Swap the Voyage call for openai.embeddings.create() if you prefer OpenAI.
"""

from __future__ import annotations

import hashlib
import math
import re

import structlog

from app.config import Settings

log = structlog.get_logger()

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")


def hash_embed(text: str, dim: int = 1536) -> list[float]:
    """Deterministic, L2-normalised vector from words and character trigrams."""
    text = _CAMEL_RE.sub(" ", text)          # CustomerStatus -> Customer Status
    vec = [0.0] * dim
    for word in _TOKEN_RE.findall(text.lower()):
        features = [f"w:{word}"]
        if word.endswith("s") and len(word) > 3:
            features.append(f"w:{word[:-1]}")  # crude singular, so "orders" meets "order"
        padded = f"#{word}#"
        features += [f"c:{padded[i:i + 3]}" for i in range(len(padded) - 2)]
        for feat in features:
            h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
            vec[h % dim] += 1.0 if (h >> 63) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class Embedder:
    def __init__(self, settings: Settings):
        self._provider = settings.embedding_provider.lower()
        self._dim = settings.embedding_dim
        self._model = settings.embedding_model
        if self._provider == "voyage":
            import voyageai

            self._client = voyageai.AsyncClient(api_key=settings.voyage_api_key)
        elif self._provider != "hash":
            raise ValueError(f"Unknown EMBEDDING_PROVIDER: {settings.embedding_provider}")

    async def embed(self, text: str) -> list[float]:
        """Embed a single string and return a float vector."""
        if self._provider == "hash":
            return hash_embed(text, self._dim)
        result = await self._client.embed([text], model=self._model, input_type="query")
        return result.embeddings[0]

    async def embed_batch(self, texts: list[str], chunk_size: int = 500) -> list[list[float]]:
        """Embed a list of strings, chunking to stay within Voyage AI's 1000-item batch limit."""
        if self._provider == "hash":
            return [hash_embed(t, self._dim) for t in texts]
        embeddings: list[list[float]] = []
        for i in range(0, len(texts), chunk_size):
            chunk = texts[i: i + chunk_size]
            result = await self._client.embed(chunk, model=self._model, input_type="document")
            embeddings.extend(result.embeddings)
            log.info("embedder.batch_progress", done=i + len(chunk), total=len(texts))
        return embeddings
