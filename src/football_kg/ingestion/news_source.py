from pathlib import Path
from urllib.parse import urlparse

import httpx

from football_kg.config import load_yaml


def load_allowlist(path: str | Path) -> list[dict[str, str]]:
    rows = load_yaml(path).get("articles", [])
    result = []
    for row in rows:
        if not isinstance(row, dict) or not str(row.get("url", "")).startswith("https://"):
            raise ValueError("each allowlisted article needs an https URL")
        result.append(row)
    return result


def fetch_allowlisted(
    path: str | Path, output_dir: str | Path, user_agent: str, timeout: float = 30
) -> list[Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with httpx.Client(headers={"User-Agent": user_agent}, timeout=timeout, follow_redirects=True) as client:
        for index, row in enumerate(load_allowlist(path), start=1):
            response = client.get(row["url"])
            response.raise_for_status()
            if urlparse(str(response.url)).hostname != urlparse(row["url"]).hostname:
                raise ValueError(f"cross-domain redirect refused: {row['url']}")
            destination = output_dir / f"article_{index:04d}.html"
            destination.write_text(response.text, encoding="utf-8")
            written.append(destination)
    return written

