import logging
from pathlib import Path
import re
from collections.abc import Sequence

import spacy
from spacy.language import Language
from spacy.tokens import Doc, DocBin
from spacy.util import compile_suffix_regex

LOGGER = logging.getLogger(__name__)
SPACY_CACHE_VERSION = 1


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


def page_doc_cache_path(
    root: str | Path,
    page: dict[str, object],
    nlp: Language,
) -> Path | None:
    """Return the cache path for one preprocessed page revision."""
    page_id = page.get("page_id")
    revision_id = page.get("revision_id")
    if page_id is None or revision_id is None:
        return None

    def safe(value: object) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value))

    model_name = nlp.meta.get("name") or nlp.lang
    model_version = nlp.meta.get("version") or spacy.__version__
    nlp_version = safe(
        f"{nlp.lang}-{model_name}-{model_version}-cache{SPACY_CACHE_VERSION}"
    )
    preprocess_version = safe(page.get("_preprocess_version", 1))
    filename = f"{safe(revision_id)}-pre{preprocess_version}-{nlp_version}.spacy"
    return Path(root) / safe(page_id) / filename


def read_page_docs(
    path: Path | None,
    nlp: Language,
    texts: Sequence[str],
) -> list[Doc] | None:
    """Read a page DocBin when it still matches the preprocessed paragraphs."""
    if path is None or not path.exists():
        return None
    try:
        docs = list(DocBin().from_disk(path).get_docs(nlp.vocab))
    except Exception as exc:
        LOGGER.warning("Ignoring unreadable spaCy cache %s: %s", path, exc)
        return None
    if len(docs) != len(texts) or any(doc.text != text for doc, text in zip(docs, texts)):
        return None
    return docs


def write_page_docs(path: Path | None, docs: Sequence[Doc]) -> None:
    """Atomically store all parsed paragraphs for one page revision."""
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    DocBin(docs=docs).to_disk(temporary)
    temporary.replace(path)


class RuleBasedNLP:
    def __init__(self, model_name: str = "en_core_web_sm") -> None:
        self.nlp = load_nlp(model_name)

    def sentences(self, text: str) -> list[str]:
        return [span.text.strip() for span in self.nlp(text).sents if span.text.strip()]
