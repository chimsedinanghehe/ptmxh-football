from pydantic import BaseModel, ConfigDict, Field, field_validator

from .enums import EntityType, VerificationStatus


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    entity_id: str
    entity_type: EntityType
    name: str
    canonical_title: str | None = None
    wikidata_id: str | None = None
    wikipedia_url: str | None = None
    aliases: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    first_seen_source: str | None = None
    country: str | None = None
    team_level: str | None = None
    verification_status: VerificationStatus = VerificationStatus.ACCEPTED

    @field_validator("entity_id", "name")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("roles")
    @classmethod
    def normalize_roles(cls, roles: list[str]) -> list[str]:
        allowed = {"player", "coach", "agent", "club"}
        normalized = sorted({role.strip().lower() for role in roles if role.strip()})
        unknown = set(normalized) - allowed
        if unknown:
            raise ValueError(f"unknown roles: {sorted(unknown)}")
        return normalized

