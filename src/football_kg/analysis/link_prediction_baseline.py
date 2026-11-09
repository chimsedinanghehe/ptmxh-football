import networkx as nx


def jaccard_candidates(graph: nx.Graph, limit: int = 100) -> list[tuple[str, str, float]]:
    rows = [(left, right, score) for left, right, score in nx.jaccard_coefficient(graph)]
    return sorted(rows, key=lambda item: (-item[2], item[0], item[1]))[:limit]


def adamic_adar_candidates(graph: nx.Graph, limit: int = 100) -> list[tuple[str, str, float]]:
    rows = [(left, right, score) for left, right, score in nx.adamic_adar_index(graph)]
    return sorted(rows, key=lambda item: (-item[2], item[0], item[1]))[:limit]

