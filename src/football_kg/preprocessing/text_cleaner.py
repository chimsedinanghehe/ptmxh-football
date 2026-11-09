import re
import unicodedata


_CITATION = re.compile(r"\[(?:\d+|citation needed)\]", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _CITATION.sub("", text)
    return _WHITESPACE.sub(" ", text).strip()

