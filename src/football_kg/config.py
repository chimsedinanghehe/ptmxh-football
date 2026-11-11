from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProjectSection(BaseModel):
    name: str
    start_season: str
    end_season: str
    primary_language: str = "en"
    extraction_method: str = "spacy_rules_only"
    use_llm: bool = False

    @model_validator(mode="after")
    def prohibit_llm(self) -> "ProjectSection":
        if self.use_llm:
            raise ValueError("use_llm must remain false for this project")
        return self


class QualitySection(BaseModel):
    target_nodes: int = Field(ge=0)
    target_edges: int = Field(ge=0)
    target_populated_relations: int = Field(ge=0, le=10)
    precision_goal: float = Field(ge=0, le=1)
    require_evidence: bool = True
    reject_uncertain_entity_link: bool = True


class CrawlSection(BaseModel):
    api_url: str = "https://en.wikipedia.org/w/api.php"
    wikipedia_only: bool = True
    min_delay_seconds: float = Field(default=1.0, ge=0)
    retries: int = Field(default=5, ge=0)
    timeout_seconds: float = Field(default=30, gt=0)
    use_cache: bool = True
    maxlag_seconds: int = Field(default=5, ge=0)


class NLPSection(BaseModel):
    spacy_model: str = "en_core_web_sm"
    process_batch_size: int = Field(default=100, gt=0)
    enable_coreference_guessing: bool = False


class InferenceSection(BaseModel):
    teammate_requires_confirmed_senior_roster: bool = True
    coach_player_requires_verified_overlap: bool = True
    aggregate_teammates_by_club: bool = True


class OutputSection(BaseModel):
    data_dir: Path = Path("data")
    output_dir: Path = Path("outputs")


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: ProjectSection
    quality: QualitySection
    crawl: CrawlSection
    nlp: NLPSection
    inference: InferenceSection
    output: OutputSection


def load_yaml(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        value = yaml.safe_load(handle) or {}
    if not isinstance(value, dict):
        raise ValueError(f"expected mapping in {path}")
    return value


def load_settings(path: str | Path = "config/project.yaml") -> Settings:
    return Settings.model_validate(load_yaml(path))
