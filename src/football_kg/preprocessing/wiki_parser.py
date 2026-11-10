from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from football_kg.preprocessing.text_cleaner import clean_text


@dataclass
class Section:
    heading: str
    paragraphs: list[str] = field(default_factory=list)


def parse_sections(html: str, soup: BeautifulSoup | None = None) -> list[Section]:
    soup = soup or BeautifulSoup(html, "html.parser")
    for unwanted in soup.select("sup.reference, style, script, .navbox, .mw-editsection"):
        unwanted.decompose()
    sections: list[Section] = [Section("Lead")]
    for element in soup.select("h2, h3, p"):
        if element.name in {"h2", "h3"}:
            heading = clean_text(element.get_text(" ", strip=True))
            sections.append(Section(heading or "Untitled"))
        elif element.name == "p":
            paragraph = clean_text(element.get_text(" ", strip=True))
            if paragraph:
                sections[-1].paragraphs.append(paragraph)
    return [section for section in sections if section.paragraphs]


def extract_anchors(html: str, soup: BeautifulSoup | None = None) -> list[dict[str, str]]:
    soup = soup or BeautifulSoup(html, "html.parser")
    result = []
    for anchor in soup.select("a[href]"):
        text = clean_text(anchor.get_text(" ", strip=True))
        title = anchor.get("title")
        if text and title:
            result.append({"text": text, "title": title, "href": anchor["href"]})
    return result
