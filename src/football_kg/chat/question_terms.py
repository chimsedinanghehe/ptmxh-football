from football_kg.chat.entity_resolution import contains_phrase as _contains_phrase
from football_kg.chat.entity_resolution import normalize as _normalize
from football_kg.config import ChatRetrievalSection


def _expanded_question(question: str, settings: ChatRetrievalSection) -> str:
    normalized = _normalize(question)
    expansions = {
        _normalize(key): _normalize(value)
        for key, value in settings.query_expansions.items()
    }
    return " ".join(
        expansions.get(token, token)
        for token in normalized.split()
    )


def _analytics_categories(
    question: str, settings: ChatRetrievalSection
) -> set[str]:
    normalized = _expanded_question(question, settings)
    requested = any(
        _contains_phrase(normalized, term)
        for raw_term in settings.analytics_terms
        if (term := _normalize(raw_term))
    )
    if not requested:
        return set()
    categories = {
        category
        for category, terms in settings.analytics_intents.items()
        if any(
            _contains_phrase(normalized, term)
            for raw_term in terms
            if (term := _normalize(raw_term))
        )
    }
    return categories or set(settings.analytics_intents)


def _relation_types_for_question(
    question: str, settings: ChatRetrievalSection
) -> set[str]:
    lead, separator, main = question.partition(",")
    if separator and _normalize(lead).startswith(("truoc khi ", "sau khi ", "sau thoi ")):
        main_types = _relation_types_for_question(main, settings)
        if main_types:
            return main_types
    normalized = _expanded_question(question, settings)
    relation_types: set[str] = set()
    for intent in settings.relation_intents.values():
        if any(
            _contains_phrase(normalized, term)
            for raw_term in intent.terms
            if (term := _normalize(raw_term))
        ):
            relation_types.update(intent.relation_types)
    return relation_types
