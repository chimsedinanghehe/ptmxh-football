import networkx as nx


def degree_top(graph: nx.Graph, limit: int = 20) -> list[tuple[str, float]]:
    scores = nx.degree_centrality(graph)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]


def betweenness_top(graph: nx.Graph, limit: int = 20) -> list[tuple[str, float]]:
    scores = nx.betweenness_centrality(graph)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]


def shortest_path(graph: nx.Graph, source: str, target: str) -> list[str]:
    return nx.shortest_path(graph, source, target)

