from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class EntityType(StrEnum):
    PERSON = "Person"
    CLUB = "Club"


class RelationType(StrEnum):
    PLAYED_FOR = "PLAYED_FOR"
    MANAGED_CLUB = "MANAGED_CLUB"
    LOANED_TO = "LOANED_TO"
    TRANSFERRED_TO = "TRANSFERRED_TO"
    TEAMMATE_OF = "TEAMMATE_OF"
    COACHED_PLAYER = "COACHED_PLAYER"
    ASSISTANT_TO = "ASSISTANT_TO"
    TACTICALLY_INFLUENCED_BY = "TACTICALLY_INFLUENCED_BY"
    REPRESENTED_BY = "REPRESENTED_BY"
    BROKERED_TRANSFER = "BROKERED_TRANSFER"
    CONFLICTED_WITH = "CONFLICTED_WITH"
    LEFT_CLUB_DUE_TO_CONFLICT = "LEFT_CLUB_DUE_TO_CONFLICT"


class VerificationStatus(StrEnum):
    CANDIDATE = "candidate"
    ACCEPTED = "accepted"
    REVIEWED = "reviewed"
    REJECTED = "rejected"


class ConfidenceTier(StrEnum):
    STRUCTURED_HIGH = "structured_high"
    RULE_HIGH = "rule_high"
    NEEDS_REVIEW = "needs_review"
    REVIEWED = "reviewed"


class TemporalGranularity(StrEnum):
    DAY = "day"
    MONTH = "month"
    YEAR = "year"
    SEASON = "season"
    UNKNOWN = "unknown"


RELATION_ENDPOINT_TYPES: dict[RelationType, tuple[set[str], set[str]]] = {
    RelationType.PLAYED_FOR: ({"player"}, {"club"}),
    RelationType.MANAGED_CLUB: ({"coach"}, {"club"}),
    RelationType.LOANED_TO: ({"player"}, {"club"}),
    RelationType.TRANSFERRED_TO: ({"player"}, {"club"}),
    RelationType.TEAMMATE_OF: ({"player"}, {"player"}),
    RelationType.COACHED_PLAYER: ({"coach"}, {"player"}),
    RelationType.ASSISTANT_TO: ({"coach"}, {"coach"}),
    RelationType.TACTICALLY_INFLUENCED_BY: ({"coach"}, {"coach"}),
    RelationType.REPRESENTED_BY: ({"player", "coach"}, {"agent"}),
    RelationType.BROKERED_TRANSFER: ({"agent"}, {"player"}),
    RelationType.CONFLICTED_WITH: ({"player", "coach"}, {"player", "coach"}),
    RelationType.LEFT_CLUB_DUE_TO_CONFLICT: ({"player", "coach"}, {"club"}),
}
