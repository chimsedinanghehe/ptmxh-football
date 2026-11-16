import hashlib
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import ConfidenceTier, RelationType, TemporalGranularity, VerificationStatus


class Relation(BaseModel):
    model_config = ConfigDict(extra="allow", use_enum_values=True)

    edge_id: str | None = None
    source_id: str
    target_id: str
    relation_type: RelationType
    context_club_id: str | None = None
    context_person_id: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    seasons: list[str] = Field(default_factory=list)
    temporal_granularity: TemporalGranularity = TemporalGranularity.UNKNOWN
    method: str
    rule_ids: list[str] = Field(default_factory=list)
    confidence_tier: ConfidenceTier
    verification_status: VerificationStatus
    evidence_refs: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    rejection_reason: str | None = None
    derived_from: list[str] = Field(default_factory=list)
    event_key: str | None = None
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    )

    @model_validator(mode="after")
    def validate_and_hash(self) -> "Relation":
        if self.source_id == self.target_id:
            raise ValueError("self-loops are forbidden")
        if self.verification_status != VerificationStatus.REJECTED.value:
            if not self.evidence_refs and not self.derived_from:
                raise ValueError("accepted relation requires evidence_refs or derived_from")
            if not self.source_urls and not self.derived_from:
                raise ValueError("accepted relation requires source_urls or derived_from")
        if self.relation_type in {
            RelationType.TEAMMATE_OF.value,
            RelationType.CONFLICTED_WITH.value,
        }:
            self.source_id, self.target_id = sorted((self.source_id, self.target_id))
        self.evidence_refs = sorted(set(self.evidence_refs))
        self.source_urls = sorted(set(self.source_urls))
        self.rule_ids = sorted(set(self.rule_ids))
        self.seasons = sorted(set(self.seasons))
        self.derived_from = sorted(set(self.derived_from))
        if not self.edge_id:
            context = "|".join(
                value
                for value in (self.context_club_id, self.context_person_id)
                if value
            )
            if self.relation_type == RelationType.TEAMMATE_OF.value:
                interval = "aggregated-by-club"
            else:
                interval = self.event_key or "|".join(
                    [self.start_date or "", self.end_date or "", ",".join(self.seasons)]
                )
            raw = "|".join(
                [str(self.relation_type), self.source_id, self.target_id, context, interval]
            )
            self.edge_id = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return self
