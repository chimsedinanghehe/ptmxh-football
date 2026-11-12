from dataclasses import dataclass

from spacy.tokens import Doc


@dataclass(frozen=True)
class SemanticDecision:
    accepted: bool
    reason: str | None = None


class SemanticFilter:
    def __init__(
        self,
        negation: list[str],
        hypothetical: list[str],
        rumour: list[str],
    ) -> None:
        self.negation = {item.lower() for item in negation}
        self.hypothetical = {item.lower() for item in hypothetical}
        self.rumour = {item.lower() for item in rumour}

    def evaluate(
        self,
        doc: Doc,
        reject_hypothetical: bool = True,
        reject_rumour: bool = False,
        anchor_start: int | None = None,
        anchor_end: int | None = None,
    ) -> SemanticDecision:
        scoped_tokens = list(doc)
        if anchor_start is not None:
            end = anchor_end or anchor_start + 1
            scoped_tokens = [
                token
                for token in doc
                if anchor_start <= token.i < end
                or anchor_start <= token.head.i < end
                or min(abs(token.i - anchor_start), abs(token.i - end)) <= 2
            ]
        words = {token.lower_ for token in scoped_tokens if not token.is_space}
        if words & self.negation or any(token.dep_ == "neg" for token in scoped_tokens):
            return SemanticDecision(False, "negation")
        if reject_hypothetical and words & self.hypothetical:
            return SemanticDecision(False, "hypothetical")
        if reject_rumour and words & self.rumour:
            return SemanticDecision(False, "speculative_news")
        if any(token.text == "?" for token in doc):
            return SemanticDecision(False, "question")
        return SemanticDecision(True)
