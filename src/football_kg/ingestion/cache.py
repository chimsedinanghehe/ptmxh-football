import hashlib
import json
from pathlib import Path
from typing import Any


class JsonCache:
    def __init__(self, root: str | Path = ".cache/mediawiki") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_key(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        path = self.root / namespace / f"{self._safe_key(key)}.json"
        if not path.exists():
            return None
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def put(self, namespace: str, key: str, value: dict[str, Any]) -> Path:
        directory = self.root / namespace
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self._safe_key(key)}.json"
        payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(path)
        return path

