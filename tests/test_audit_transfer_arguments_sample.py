"""Real Wikipedia evidence cases for transfer extraction (development set).

Sentences and URLs are frozen from data/processed/evidence_review.csv. Expected
labels were checked against each sentence and the project's transfer ontology,
not copied from the Full Semantic Audit verdict. The holdout pages below have
no examples or expected labels in this test.
"""

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import unquote

import pytest

from football_kg.extraction.text_relations import TextRelationExtractor
from football_kg.models.entity import Entity


@dataclass(frozen=True)
class Case:
    group: str
    source_id: str
    source_name: str
    target_id: str
    target_name: str
    sentence: str
    url: str
    accepted: bool
    role: str = "player"


# Reserve entire source pages, rather than individual edges, for later evaluation.
HOLDOUT_PAGES = frozenset({
    "https://en.wikipedia.org/wiki/George_Eastham",
    "https://en.wikipedia.org/wiki/Nicky_Maynard",
    "https://en.wikipedia.org/wiki/Arjen_Robben",
    "https://en.wikipedia.org/wiki/Sam_Howes",
    "https://en.wikipedia.org/wiki/Kamil_Grabara",
    "https://en.wikipedia.org/wiki/Lawrence_Vigouroux",
    "https://en.wikipedia.org/wiki/Dominic_Solanke",
    "https://en.wikipedia.org/wiki/Dillon_Phillips",
})

CLUB_ALIASES = {
    "wd:Q8682": ["Real Madrid"],
    "wd:Q18739": ["Sunderland"],
    "wd:Q18741": ["Tottenham Hotspur"],
    "wd:Q18716": ["Newcastle United"],
    "wd:Q170703": ["Boca Juniors"],
    "wd:Q1457": ["Sampdoria"],
    "wd:Q852753": ["Queen's Park"],
    "wd:Q19568": ["Bournemouth"],
    "wd:Q10329": ["Sevilla"],
    "wd:Q19462": ["Charlton Athletic"],
    "wd:Q732002": ["Royal Antwerp"],
    "wd:Q2655899": ["Al-Riyadh"],
    "wd:Q47965": ["Torquay United"],
    "wd:Q81888": ["Ajax"],
    "wd:Q208228": ["Reims"],
    "wd:Q1046939": ["Raith Rovers"],
    "wd:Q18711": ["Aston Villa"],
    "wd:Q75684": ["Braga"],
    "wd:Q7845531": ["Troon"],
    "wd:Q48953": ["Wycombe Wanderers"],
}

CASES = (
    # Wrong actor: the page subject is only an opponent, relative or bystander.
    Case("actor", "wd:Q615", "Lionel Messi", "wd:Q8682", "Real Madrid CF",
         "After this, Ronaldo transferred to Real Madrid , the main rivals of Barcelona, which resulted in Messi facing Ronaldo many times in El Clásico , which ranks among the world's most viewed annual sports events. ",
         "https://en.wikipedia.org/wiki/Lionel_Messi", False),
    Case("actor", "wd:Q15199", "Jack Wilshere", "wd:Q41420", "Borussia Dortmund",
         "Meanwhile, club stalwart Jack Wilshere departed following the expiry of his contract, after 17 years at the club, and Greek central defender Sokratis joined the club from Borussia Dortmund for £14.8 million on 8 July. ",
         "https://en.wikipedia.org/wiki/2018%E2%80%9319_Arsenal_F.C._season", False),
    Case("actor", "wd:Q591663", "Len Shackleton", "wd:Q18739", "Sunderland A.F.C.",
         "He was the elder brother to Irene and John; John went on to sign for Sunderland , though never played a first team game and quit the game to become a chiropodist and tennis coach. ",
         "https://en.wikipedia.org/wiki/Len_Shackleton", False),
    Case("actor", "wd:Q113547044", "Ashley Phillips", "wd:Q18741", "Tottenham Hotspur F.C.",
         "On 5 August 2023, Phillips signed for Premier League club Tottenham Hotspur after they activated his £2m release clause. ",
         "https://en.wikipedia.org/wiki/Ashley_Phillips", True),
    Case("actor", "wd:Q111464601", "William Osula", "wd:Q18716", "Newcastle United F.C.",
         "On 8 August 2024, Newcastle United announced the signing of Osula for £10,000,000 with a further £5,000,000 in add-ons. ",
         "https://en.wikipedia.org/wiki/William_Osula", True),

    # Wrong destination: an origin club or similarly named club is not the target.
    Case("destination", "wd:Q17515", "Diego Maradona", "wd:Q170703", "Boca Juniors",
         "In June 1982, Diego Maradona was signed for a world record fee of £5 million from Boca Juniors . ",
         "https://en.wikipedia.org/wiki/FC_Barcelona", False),
    Case("destination", "wd:Q342228", "Stefano Okaka", "wd:Q1457", "UC Sampdoria",
         "On 28 July 2015, Okaka joined Belgian side Anderlecht from Sampdoria for a reported fee of €3 million.",
         "https://en.wikipedia.org/wiki/Stefano_Okaka", False),
    Case("destination", "wd:Q942124", "John Gregory (footballer)", "wd:Q852753", "Queen's Park F.C.",
         "He scored seven goals in 72 games over the next two seasons, before dropping down into the Second Division to sign for Queen's Park Rangers.",
         "https://en.wikipedia.org/wiki/John_Gregory_(footballer)", False),
    Case("destination", "wd:Q18921915", "Mason Holgate", "wd:Q1051203", "Qatar SC",
         "In July 2025, Holgate moved to Qatar, signing for Qatar Stars League side Al-Gharafa on a free transfer, signing a two-year deal with an option for an extra year.",
         "https://en.wikipedia.org/wiki/Mason_Holgate", False),
    Case("destination", "wd:Q19871581", "Tyler Adams", "wd:Q19568", "AFC Bournemouth",
         "He joined Leeds United in July 2022, but following relegation he signed for Bournemouth in August 2023 for five years. ",
         "https://en.wikipedia.org/wiki/Tyler_Adams", True),
    Case("destination", "wd:Q115453", "Ivan Rakitić", "wd:Q10329", "Sevilla FC",
         "On 1 September 2020, Rakitić signed for Sevilla on a four-year contract, returning to the club after six years for a nominal €1.5m fee.",
         "https://en.wikipedia.org/wiki/Ivan_Rakiti%C4%87", True),

    # Uncompleted offers/considerations contrasted with completed free transfers.
    Case("completion", "wd:Q334388", "Sam Allardyce", "wd:Q19462", "Charlton Athletic F.C.",
         "He came close to joining Charlton Athletic on a free transfer in March 1983, but Charlton boss Lennie Lawrence did not complete the move before the end of the transfer deadline. ",
         "https://en.wikipedia.org/wiki/Sam_Allardyce", False),
    Case("completion", "wd:Q7399978", "Saido Berahino", "wd:Q18741", "Tottenham Hotspur F.C.",
         "In August 2015, West Bromwich Albion rejected a bid estimated at £15 million for Berahino to sign for Tottenham Hotspur , with the club valuing him at £25 million. ",
         "https://en.wikipedia.org/wiki/Saido_Berahino", False),
    Case("completion", "wd:Q969520", "Michael Essien", "wd:Q732002", "Royal Antwerp FC",
         "He, therefore, considered joining Belgian feeder club Royal Antwerp . ",
         "https://en.wikipedia.org/wiki/Michael_Essien", False),
    Case("completion", "wd:Q38664927", "Ismaila Soro", "wd:Q2655899", "Al-Riyadh SC",
         "On 18 August 2025, Soro joined Al-Riyadh on a free transfer.",
         "https://en.wikipedia.org/wiki/Ismaila_Soro", True),
    Case("completion", "wd:Q1286545", "Sean McGinty", "wd:Q47965", "Torquay United F.C.",
         "In June 2016, he signed for Torquay United , where he spent two seasons before moving to Scottish club Partick Thistle . ",
         "https://en.wikipedia.org/wiki/Sean_McGinty", True),

    # Senior transfer versus academy, reserve, loan and managerial work.
    Case("move_kind", "wd:Q17163", "Johan Cruyff", "wd:Q81888", "AFC Ajax",
         "Cruyff joined the Ajax youth system on his tenth birthday. ",
         "https://en.wikipedia.org/wiki/Johan_Cruyff", False),
    Case("move_kind", "wd:Q133248014", "Ewen Jaouen", "wd:Q208228", "Stade de Reims",
         "On 3 July 2023, Jaouen signed for Reims 's reserve team. ",
         "https://en.wikipedia.org/wiki/Ewen_Jaouen", False),
    Case("move_kind", "wd:Q2489962", "Steven Anderson", "wd:Q1046939", "Raith Rovers F.C.",
         "Anderson joined Raith Rovers on a season long loan on 6 September 2019. ",
         "https://en.wikipedia.org/wiki/Steven_Anderson", False),
    Case("move_kind", "wd:Q518211", "Otto Rehhagel", "wd:Q102720", "Hertha BSC",
         "Rehhagel signed for ailing Bundesliga club Hertha BSC and was manager of the club between 18 February 2012 and 30 June 2012. ",
         "https://en.wikipedia.org/wiki/Otto_Rehhagel", False, "coach"),
    Case("move_kind", "wd:Q470741", "Alan Curbishley", "wd:Q18711", "Aston Villa F.C.",
         "He joined local rivals Aston Villa in 1983 but a change of managers saw him transferred again to Charlton Athletic the following year. ",
         "https://en.wikipedia.org/wiki/Alan_Curbishley", True),

    # Audit-label boundaries: a completed signing or re-signing still counts.
    Case("boundary", "wd:Q459707", "Diego Costa", "wd:Q75684", "S.C. Braga",
         "Costa signed for his first European club in February 2006, Portugal's Braga . ",
         "https://en.wikipedia.org/wiki/Diego_Costa", True),
    Case("boundary", "wd:Q1406968", "Christian Nadé", "wd:Q7845531", "Troon F.C.",
         "Nadé re-signed for his former club Troon to play alongside his former Hearts team-mates Ryan Stevenson and Jordan Morton for their debut season in the West of Scotland Football League on 7 July 2020.",
         "https://en.wikipedia.org/wiki/Christian_Nad%C3%A9", True),
    Case("boundary", "wd:Q2639636", "Matt Phillips", "wd:Q48953", "Wycombe Wanderers F.C.",
         "Phillips signed for Wycombe Wanderers at the age of eight when he was spotted playing in a five-a-side tournament. ",
         "https://en.wikipedia.org/wiki/Matt_Phillips", False),
)


def is_holdout_page(source_url: str) -> bool:
    """Freeze an independent page-level partition for later full-audit evaluation."""
    if source_url in HOLDOUT_PAGES:
        return True
    if source_url in {case.url for case in CASES}:
        return False
    digest = sha256(f"transfer-audit-holdout-v1:{source_url}".encode("utf-8")).digest()
    return digest[0] < 64  # About one quarter of previously unseen source pages.


def is_holdout_edge(source_urls: list[str], source_id: str, target_id: str) -> bool:
    """Keep development pairs and mixed-source events out of evaluation."""
    development_pairs = {(case.source_id, case.target_id) for case in CASES}
    return (
        bool(source_urls)
        and (source_id, target_id) not in development_pairs
        and all(is_holdout_page(url) for url in source_urls)
    )


def _entity(entity_id: str, name: str, kind: str, role: str, aliases: list[str]) -> Entity:
    return Entity(
        entity_id=entity_id,
        entity_type=kind,
        name=name,
        roles=[role],
        aliases=aliases,
        verification_status="accepted",
    )


@pytest.mark.parametrize(
    "case", CASES, ids=lambda c: f"{c.group}:{c.source_name}:{c.target_name}"
)
def test_transfer_evidence_from_real_wikipedia(case: Case) -> None:
    assert not is_holdout_page(case.url)
    source = _entity(case.source_id, case.source_name, "Person", case.role, [])
    target = _entity(
        case.target_id, case.target_name, "Club", "club",
        CLUB_ALIASES.get(case.target_id, []),
    )
    # Competing names expose the actor/club attachment error without adding a
    # fabricated sentence or importing the entire changing production graph.
    competitors = [
        _entity("wd:Q11571", "Cristiano Ronaldo", "Person", "player", ["Ronaldo"]),
        _entity("wd:Q18723", "Queens Park Rangers F.C.", "Club", "club", ["Queen's Park Rangers"]),
        _entity("wd:Q428211", "Al-Gharafa SC", "Club", "club", ["Al-Gharafa"]),
    ]
    entities = [source, target, *(
        item for item in competitors
        if item.entity_id not in {case.source_id, case.target_id}
    )]
    page_title = unquote(case.url.rsplit("/", 1)[-1]).replace("_", " ")
    rows, evidence = TextRelationExtractor(entities).extract(
        case.sentence, case.url, page_title=page_title, source_type="wikipedia"
    )
    matching = [
        row for row in rows
        if str(row.relation_type) == "TRANSFERRED_TO"
        and str(row.verification_status) in {"accepted", "reviewed"}
        and row.source_id == case.source_id
        and row.target_id == case.target_id
    ]

    assert bool(matching) is case.accepted
    for row in matching:
        assert row.source_urls == [case.url]
        assert any(
            item.evidence_id in row.evidence_refs and item.sentence == case.sentence
            for item in evidence
        )
