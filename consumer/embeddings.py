"""Generate vectors for business descriptions with the local CPU model."""

import asyncio
from functools import lru_cache
from math import isfinite

from fastembed import TextEmbedding
from pgvector import Vector

_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
_DIMENSIONS = 384


class DescriptionEmbedder:
    """Load MiniLM once and reuse it for description embeddings."""

    def __init__(self) -> None:
        self._model = TextEmbedding(
            model_name=_MODEL_NAME, providers=["CPUExecutionProvider"]
        )
        self._cached_infer = lru_cache(maxsize=256)(self._infer_values)

    async def embed_nonblank(self, description: str) -> Vector:
        """Embed a prepared, nonblank description."""
        values = await asyncio.to_thread(self._cached_infer, description)
        return Vector(list(values))

    def _infer_values(self, text: str) -> tuple[float, ...]:
        values = next(iter(self._model.embed([text])), None)
        if values is None or values.shape != (_DIMENSIONS,):
            raise RuntimeError(f"Expected a {_DIMENSIONS}-dimensional embedding")
        if not all(isfinite(value) for value in values) or not any(values):
            raise RuntimeError("Expected a finite, nonzero embedding")
        return tuple(values.tolist())
