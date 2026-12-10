from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .enums import EntityType, VerificationStatus


# "1901", "2026-05" or "1981-11-25": the string's length is its precision.
PartialDate = Annotated[str, StringConstraints(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$")]

PERSON_PROFILE_FIELDS = (
    "birth_date",
    "birth_place",
    "death_date",
    "death_place",
    "height_cm",
    "positions",
    "nationality",
)
CLUB_PROFILE_FIELDS = ("nicknames", "founded", "ground", "capacity", "league")
PROFILE_FIELDS = ("full_name", *PERSON_PROFILE_FIELDS, *CLUB_PROFILE_FIELDS)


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
    # Profile read from the entity's own Wikipedia infobox at profile_revision_id.
    full_name: str | None = None
    birth_date: PartialDate | None = None
    birth_place: str | None = None
    death_date: PartialDate | None = None
    death_place: str | None = None
    height_cm: int | None = Field(default=None, ge=140, le=230)
    positions: list[str] = Field(default_factory=list)
    # The national team the player represents: most-capped senior side, else latest youth side.
    nationality: str | None = None
    nicknames: list[str] = Field(default_factory=list)
    founded: PartialDate | None = None
    ground: str | None = None
    capacity: int | None = Field(default=None, ge=0)
    league: str | None = None
    profile_page_id: str | None = None
    profile_revision_id: str | None = None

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

    @model_validator(mode="after")
    def profile_matches_type(self) -> "Entity":
        foreign = CLUB_PROFILE_FIELDS if self.entity_type == "Person" else PERSON_PROFILE_FIELDS
        present = [field for field in foreign if getattr(self, field)]
        if present:
            raise ValueError(f"{self.entity_type} cannot carry {present}")
        if self.profile_revision_id is None and self.has_profile():
            raise ValueError("profile fields need profile_revision_id")
        return self

    def has_profile(self) -> bool:
        return any(getattr(self, field) for field in PROFILE_FIELDS)

    @property
    def profile_source_url(self) -> str | None:
        """Permalink to the exact revision the profile was read from."""
        if self.profile_revision_id is None:
            return None
        return f"https://en.wikipedia.org/w/index.php?oldid={self.profile_revision_id}"
