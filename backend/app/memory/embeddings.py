from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Iterable

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_SOURCE = "Qdrant/all-MiniLM-L6-v2-onnx"
MODEL_REVISION = "d13954661f83248295ba75c1ed411eef3b7b936e"
MODEL_DIMENSIONS = 384
MODEL_SIZE_BYTES = 90_387_630


class EmbeddingModelUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=2)
def _load_model(model_path: str):
    directory = Path(model_path)
    if not directory.is_dir() or not (directory / "model.onnx").is_file():
        raise EmbeddingModelUnavailable("The configured local embedding model files are unavailable.")
    try:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]
    except ImportError:
        raise EmbeddingModelUnavailable(
            "Install the optional backend memory dependencies to use embedding retrieval."
        ) from None
    try:
        return TextEmbedding(
            model_name=MODEL_ID,
            specific_model_path=str(directory),
            local_files_only=True,
            threads=2,
        )
    except Exception as exc:
        raise EmbeddingModelUnavailable(
            f"The configured local embedding model could not be loaded ({exc.__class__.__name__})."
        ) from None


def embed_texts(texts: Iterable[str], *, model_path: str | Path | None) -> list[list[float]]:
    if model_path is None:
        raise EmbeddingModelUnavailable(
            "Set VOYAGEMIND_EMBEDDING_MODEL_PATH to a prepared local embedding model directory."
        )
    vectors = _load_model(str(Path(model_path).resolve())).embed(list(texts))
    result = [[float(value) for value in vector] for vector in vectors]
    if any(len(vector) != MODEL_DIMENSIONS for vector in result):
        raise EmbeddingModelUnavailable("The local embedding model returned an unexpected dimension.")
    return result
