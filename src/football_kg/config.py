from pathlib import Path
from typing import Any, Literal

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


class ChatRelationIntentSection(BaseModel):
    terms: set[str]
    relation_types: set[str]


class ChatRetrievalSection(BaseModel):
    entity_limit: int = Field(gt=0)
    candidate_limit: int = Field(gt=0)
    min_token_length: int = Field(gt=0)
    max_edges: int = Field(gt=0)
    max_citations: int = Field(gt=0)
    max_hops: int = Field(gt=0, le=4)
    path_limit: int = Field(gt=0)
    direction: Literal["both", "outgoing"]
    require_evidence: bool
    include_neighbors_for_multi_entity: bool
    analytics_top_limit: int = Field(gt=0, le=20)
    stopwords: set[str]
    query_expansions: dict[str, str]
    entity_aliases: dict[str, str] = Field(default_factory=dict)
    relation_intents: dict[str, ChatRelationIntentSection]
    analytics_terms: set[str]
    analytics_intents: dict[str, set[str]]
    general_relation_terms: set[str] = Field(default_factory=set)
    follow_up_terms: set[str] = Field(default_factory=set)


class ChatGenerationSection(BaseModel):
    history_limit: int = Field(ge=0)
    max_tokens: int = Field(gt=0)
    response_language: str
    prompt_path: Path
    insufficient_evidence_message: str
    semantic_classifier_enabled: bool = True
    classifier_prompt_path: Path = Path("config/chat_classifier_prompt.txt")
    # always: luôn gọi LLM classifier trước.
    # when_ambiguous: bỏ qua classifier khi bộ rule đã cho kế hoạch tất định.
    classifier_mode: Literal["always", "when_ambiguous"] = "when_ambiguous"
    # legacy: classifier intent + luật hậu kiểm. llm_first: planner ra truy vấn có kiểu.
    planner: Literal["legacy", "llm_first"] = "legacy"
    planner_prompt_path: Path = Path("config/chat_planner_prompt.txt")


class ChatProviderSection(BaseModel):
    api_style: Literal["google", "responses", "chat_completions"]
    model_env: str
    default_model: str
    api_key_env: str | None = None
    base_url_env: str | None = None
    default_base_url: str | None = None
    timeout_seconds: float = Field(gt=0)
    max_retries: int = Field(ge=0)
    min_completion_tokens_by_model: dict[str, int] = Field(default_factory=dict)
    reasoning_effort_by_model: dict[str, Literal["none", "low", "medium", "high"]] = Field(
        default_factory=dict,
    )


class ChatRuntimeSection(BaseModel):
    provider_env: str
    model_env: str
    parameter_count_env: str
    require_snapshot_match: bool


class ChatSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtime: ChatRuntimeSection
    retrieval: ChatRetrievalSection
    generation: ChatGenerationSection
    providers: dict[str, ChatProviderSection]


def load_yaml(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        value = yaml.safe_load(handle) or {}
    if not isinstance(value, dict):
        raise ValueError(f"expected mapping in {path}")
    return value


def load_settings(path: str | Path = "config/project.yaml") -> Settings:
    return Settings.model_validate(load_yaml(path))


def load_chat_settings(path: str | Path = "config/chat.yaml") -> ChatSettings:
    return ChatSettings.model_validate(load_yaml(path))
