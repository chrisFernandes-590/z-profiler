import json
import re
from datetime import datetime
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "failures.jsonl"


def mask_pii(text: str) -> str:
    text = re.sub(r"\b(?:\d[ -]?){13,19}\b", "[CARD]", text)
    return re.sub(r"\b\d{9,18}\b", "[NUMBER]", text)


class FailureLogger:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, query: str, failure_type: str, details: dict | None = None) -> None:
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "query": mask_pii(query),
            "failure_type": failure_type,
            "details": mask_pii(json.dumps(details or {}, default=str)),
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
