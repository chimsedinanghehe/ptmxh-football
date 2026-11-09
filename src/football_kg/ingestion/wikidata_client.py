import httpx


def lookup_entity(qid: str, user_agent: str, timeout: float = 30) -> dict[str, object]:
    if not qid.startswith("Q") or not qid[1:].isdigit():
        raise ValueError("invalid Wikidata QID")
    response = httpx.get(
        "https://www.wikidata.org/wiki/Special:EntityData/" + qid + ".json",
        headers={"User-Agent": user_agent},
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()["entities"][qid]

