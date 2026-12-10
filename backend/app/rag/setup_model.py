"""Install the pinned MiniLM model files for local development and Docker builds."""

import os
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from .embeddings import DEFAULT_MODEL_DIR

MODEL_URL = (
    "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2"
    "/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
)
MODEL_FILES = (
    ("tokenizer.json", "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
    ("onnx/model_quint8_avx2.onnx", "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
)


def install_model() -> None:
    directory = Path(os.getenv("RAG_MODEL_DIR") or DEFAULT_MODEL_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        for source, checksum in MODEL_FILES:
            path = Path(temp) / Path(source).name
            with urlopen(f"{MODEL_URL}/{source}", timeout=60) as response, path.open("wb") as output:
                copyfileobj(response, output)
            with path.open("rb") as model_file:
                if file_digest(model_file, "sha256").hexdigest() != checksum:
                    raise RuntimeError("A downloaded embedding model file failed checksum verification.")
        for file in Path(temp).iterdir():
            file.replace(directory / file.name)


if __name__ == "__main__":
    install_model()
    print("Installed the pinned MiniLM embedding model.")
