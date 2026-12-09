import json
import os
from pathlib import Path

import pytest

from football_kg.models.entity import Entity

# Model giả trong test không được ghi vào log LLM thật.
os.environ.setdefault("CHAT_LLM_LOG", "")


@pytest.fixture()
def fixture_payload() -> dict[str, object]:
    return json.loads(Path("tests/fixtures/offline_demo.json").read_text(encoding="utf-8"))


@pytest.fixture()
def entities(fixture_payload: dict[str, object]) -> list[Entity]:
    return [Entity.model_validate(row) for row in fixture_payload["entities"]]

