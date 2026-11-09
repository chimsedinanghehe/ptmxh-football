import hashlib

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str | None = None
    source_url: str
    page_id: str | None = None
    revision_id: str | None = None
    section: str | None = None
    sentence: str
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    retrieved_at: str
    source_type: str = "fixture"
    source_license: str | None = None
    extractor_version: str = "0.1.0"

    @model_validator(mode="after")
    def set_stable_id(self) -> "Evidence":
        if not self.source_url or not self.sentence.strip():
            raise ValueError("evidence requires source_url and sentence")
        if self.char_start is not None and self.char_end is not None:
            if self.char_end < self.char_start:
                raise ValueError("char_end must be >= char_start")
        if not self.evidence_id:
            key = "|".join(
                [
                    self.source_url,
                    self.revision_id or "",
                    self.section or "",
                    self.sentence.strip(),
                ]
            )
            self.evidence_id = "ev:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self

