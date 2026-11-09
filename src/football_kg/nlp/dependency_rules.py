"""Dependency-oriented helpers.

The production model supplies dependency labels; phrase matches identify candidate clauses,
while argument selection and semantic checks preserve direction and reject unsupported claims.
"""

from spacy.tokens import Doc


def has_dependency_parse(doc: Doc) -> bool:
    return doc.has_annotation("DEP")

