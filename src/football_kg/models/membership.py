import hashlib

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RosterMembership(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_id: str | None = None
    player_id: str
    club_id: str
    season_id: str
    squad_level: str = "senior"
    roster_status: str = "confirmed"
    start_date: str | None = None
    end_date: str | None = None
    source_url: str
    evidence_refs: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def stable_id(self) -> "RosterMembership":
        if not self.membership_id:
            raw = f"{self.player_id}|{self.club_id}|{self.season_id}|{self.squad_level}"
            self.membership_id = "roster:" + hashlib.sha256(raw.encode()).hexdigest()[:24]
        return self


class ManagerSpell(BaseModel):
    model_config = ConfigDict(extra="forbid")

    managerial_spell_id: str | None = None
    coach_id: str
    club_id: str
    seasons: list[str] = Field(default_factory=list)
    start_date: str | None = None
    end_date: str | None = None
    temporal_granularity: str = "season"
    role: str = "head_coach"
    source_url: str
    evidence_refs: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def stable_id(self) -> "ManagerSpell":
        if not self.managerial_spell_id:
            raw = "|".join(
                [self.coach_id, self.club_id, self.start_date or "", self.end_date or "", *self.seasons]
            )
            self.managerial_spell_id = "spell:" + hashlib.sha256(raw.encode()).hexdigest()[:24]
        return self

