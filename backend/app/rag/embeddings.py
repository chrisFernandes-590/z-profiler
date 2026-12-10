from __future__ import annotations

import os
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from threading import Lock

EMBEDDING_DIMENSIONS = 384
PASSAGE_TOKENS = 220
PASSAGE_OVERLAP = 30
MODEL_TOKENS = 256
BATCH_SIZE = 8
DEFAULT_MODEL_DIR = Path(__file__).resolve().parents[2] / "data" / "rag-model"
_model_lock = Lock()


class EmbeddingUnavailable(RuntimeError):
    """The local embedding model could not process text."""


def _model_dir() -> Path:
    return Path(os.getenv("RAG_MODEL_DIR") or DEFAULT_MODEL_DIR)


@cache
def _tokenizer(directory: Path):
    try:
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        # The upstream tokenizer file sets a 128-token limit and fixed padding.
        # Chunking needs all offsets, and inference controls its own padding.
        tokenizer.no_truncation()
        tokenizer.no_padding()
        return tokenizer
    except Exception as exc:
        raise EmbeddingUnavailable(
            "The embedding tokenizer could not be loaded."
        ) from exc


@cache
def _session(directory: Path):
    try:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return ort.InferenceSession(
            str(directory / "model_quint8_avx2.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
    except Exception as exc:
        raise EmbeddingUnavailable("The embedding model could not be loaded.") from exc


def passage_spans(text: str) -> Iterator[tuple[int, int]]:
    """Return character ranges aligned to model tokens and whole words."""
    encoding = _tokenizer(_model_dir()).encode(text, add_special_tokens=False)
    offsets = encoding.offsets
    words = encoding.word_ids
    start = 0
    while start < len(offsets):
        end = min(start + PASSAGE_TOKENS, len(offsets))
        while end < len(offsets) and end > start + 1 and words[end - 1] == words[end]:
            end -= 1
        yield offsets[start][0], offsets[end - 1][1]
        if end == len(offsets):
            break

        # Keep the overlap at or below the target and start on a word boundary.
        start = max(start + 1, end - PASSAGE_OVERLAP)
        while start < end and words[start - 1] == words[start]:
            start += 1


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    import numpy as np

    directory = _model_dir()
    tokenizer = _tokenizer(directory)
    with _model_lock:
        session = _session(directory)
    required_inputs = {item.name for item in session.get_inputs()}
    pad_id = tokenizer.token_to_id("[PAD]")
    if pad_id is None:
        raise EmbeddingUnavailable("The embedding tokenizer has no padding token.")

    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        token_lists = []
        for text in texts[start : start + BATCH_SIZE]:
            ids = tokenizer.encode(text).ids
            if len(ids) > MODEL_TOKENS:
                ids = ids[: MODEL_TOKENS - 1] + ids[-1:]
            token_lists.append(ids)

        shape = (len(token_lists), max(map(len, token_lists)))
        input_ids = np.full(shape, pad_id, dtype=np.int64)
        masks = np.zeros(shape, dtype=np.int64)
        for row, ids in enumerate(token_lists):
            input_ids[row, : len(ids)] = ids
            masks[row, : len(ids)] = 1

        inputs = {"input_ids": input_ids, "attention_mask": masks}
        if "token_type_ids" in required_inputs:
            inputs["token_type_ids"] = np.zeros(shape, dtype=np.int64)
        try:
            with _model_lock:
                hidden = session.run(["last_hidden_state"], inputs)[0]
        except Exception as exc:
            raise EmbeddingUnavailable("Local embedding inference failed.") from exc

        # MiniLM averages token embeddings over non-padding tokens, then normalizes.
        weights = masks[:, :, None].astype(hidden.dtype)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if pooled.shape != (len(token_lists), EMBEDDING_DIMENSIONS) or not (
            np.all(np.isfinite(pooled)) and np.all(norms > 0)
        ):
            raise EmbeddingUnavailable("The embedding model returned invalid vectors.")
        vectors.extend((pooled / norms).tolist())
    return vectors
