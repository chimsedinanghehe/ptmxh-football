import logging

import spacy
from spacy.language import Language
from spacy.util import compile_suffix_regex

LOGGER = logging.getLogger(__name__)


def load_nlp(model_name: str = "en_core_web_sm") -> Language:
    try:
        nlp = spacy.load(model_name)
    except OSError:
        LOGGER.warning("spaCy model %s unavailable; using deterministic English tokenizer", model_name)
        nlp = spacy.blank("en")
        nlp.add_pipe("sentencizer")
    # The default tokenizer treats single-letter initials as abbreviations ("X.").
    # Fixture club placeholders and some real initials must still link before punctuation.
    suffixes = list(nlp.Defaults.suffixes) + [r"\."]
    nlp.tokenizer.suffix_search = compile_suffix_regex(suffixes).search
    return nlp


class RuleBasedNLP:
    def __init__(self, model_name: str = "en_core_web_sm") -> None:
        self.nlp = load_nlp(model_name)

    def sentences(self, text: str) -> list[str]:
        return [span.text.strip() for span in self.nlp(text).sents if span.text.strip()]
