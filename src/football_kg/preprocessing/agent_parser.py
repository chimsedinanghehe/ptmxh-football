import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text


_BEFORE_AGENT = re.compile(
    r"(?:represented\s+by\s+(?:an?\s+)?agent|"
    r"changed\s+(?:his|her|their)\s+representation\s+to|"
    r"(?:his|her|their|the|an?)\s+agent|agent)\s*$",
    re.IGNORECASE,
)
_AFTER_AGENT_RELATION = re.compile(
    r"^[\s,()–—-]*(?:became|is|was)\b.{0,70}\b(?:his|her|their|the)\s+agent\b",
    re.IGNORECASE,
)
_AFTER_AGENT_OCCUPATION = re.compile(
    r"^[\s,()–—-]*,?\s*(?:a|the)\s+(?:football\s+|sports\s+)?agent\b",
    re.IGNORECASE,
)
_ASSISTANT_TARGET = re.compile(
    r"\b(?:assistant(?:\s+coach|\s+manager)?\s+to|deput(?:y|ies)\s+to)\s*$",
    re.IGNORECASE,
)
_ASSISTANT_STAFF_TARGET = re.compile(
    r"\bassistant(?:\s+coach|\s+manager)?\s+to\b.{1,90}"
    r"\b(?:head\s+coach|manager)\s*$",
    re.IGNORECASE,
)
_TACTICAL_TARGET = re.compile(
    r"\b(?:playing\s+under|tactically\s+influenced\s+by|influenced\s+by|"
    r"tactical\s+(?:elements\s+)?used\s+by|tactical\s+inspiration\s+from|"
    r"tactical\s+principles\s+from)\s*$",
    re.IGNORECASE,
)
_CONFLICT_TARGET = re.compile(
    r"\b(?:falling\s+out\s+with|fell\s+out\s+with|dispute\s+with|clashed\s+with)"
    r"(?:.{0,45}\b(?P<role>manager|coach|player)\b)?\s*$",
    re.IGNORECASE,
)


def parse_agent_mentions(
    html: str, soup: BeautifulSoup | None = None
) -> list[dict[str, str]]:
    """Return linked people explicitly described as an agent/representative."""
    soup = soup or BeautifulSoup(html, "html.parser")
    result: dict[str, dict[str, str]] = {}
    for paragraph in soup.select("p"):
        sentence = clean_text(paragraph.get_text(" ", strip=True))
        lowered = sentence.casefold()
        if "agent" not in lowered and "representation" not in lowered:
            continue
        for anchor in paragraph.select("a[title]"):
            title = str(anchor.get("title") or "").strip()
            name = clean_text(anchor.get_text(" ", strip=True))
            if not title or not name or ":" in title:
                continue
            position = lowered.find(name.casefold())
            if position < 0:
                continue
            before = sentence[max(0, position - 100) : position]
            after = sentence[position + len(name) : position + len(name) + 110]
            if "free agent" in before.casefold()[-30:]:
                continue
            before_relation = bool(_BEFORE_AGENT.search(before))
            after_relation = bool(_AFTER_AGENT_RELATION.search(after))
            occupation_only = bool(_AFTER_AGENT_OCCUPATION.search(after))
            if not (before_relation or after_relation or occupation_only):
                continue
            result.setdefault(
                title.casefold(),
                {
                    "title": title,
                    "name": name,
                    "role": "agent",
                    "url": "https://en.wikipedia.org/wiki/"
                    + quote(title.replace(" ", "_")),
                    "relationship": (
                        "represented_by" if before_relation or after_relation else "occupation"
                    ),
                    "sentence": sentence,
                },
            )
    return list(result.values())


def parse_relation_person_mentions(
    html: str, soup: BeautifulSoup | None = None
) -> list[dict[str, str]]:
    """Find linked people directly filling a target slot in assignment relations."""
    soup = soup or BeautifulSoup(html, "html.parser")
    result: dict[str, dict[str, str]] = {}
    for paragraph in soup.select("p"):
        sentence = clean_text(paragraph.get_text(" ", strip=True))
        lowered = sentence.casefold()
        if not any(
            cue in lowered
            for cue in (
                "assistant",
                "deputy to",
                "deputies to",
                "influenced by",
                "playing under",
                "tactical elements used by",
                "falling out with",
                "fell out with",
                "dispute with",
                "clashed with",
            )
        ):
            continue
        for anchor in paragraph.select("a[title]"):
            title = str(anchor.get("title") or "").strip()
            name = clean_text(anchor.get_text(" ", strip=True))
            if not title or not name or ":" in title:
                continue
            position = lowered.find(name.casefold())
            if position < 0:
                continue
            before = sentence[max(0, position - 150) : position]
            after = sentence[position + len(name) : position + len(name) + 50]
            relationship: str | None = None
            role = "coach"
            if _ASSISTANT_TARGET.search(before):
                # In "assistant manager to [Club] head coach [Person]", the first
                # anchor is the club context, not the supervising coach.
                if not re.match(r"^[\s,()–—-]*(?:head\s+coach|manager)\b", after, re.I):
                    relationship = "assistant"
            elif _ASSISTANT_STAFF_TARGET.search(before):
                relationship = "assistant"
            elif _TACTICAL_TARGET.search(before):
                relationship = "tactical"
            else:
                conflict = _CONFLICT_TARGET.search(before)
                if conflict:
                    relationship = "conflict"
                    role = "player" if (conflict.group("role") or "").lower() == "player" else "coach"
            if relationship is None:
                continue
            result.setdefault(
                title.casefold(),
                {
                    "title": title,
                    "name": name,
                    "role": role,
                    "relationship": relationship,
                    "url": "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_")),
                    "sentence": sentence,
                },
            )
    return list(result.values())
