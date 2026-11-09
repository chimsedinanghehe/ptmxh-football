import networkx as nx


def louvain(graph: nx.Graph, seed: int = 42) -> tuple[list[set[str]], float]:
    if graph.number_of_edges() == 0:
        return [{node} for node in graph.nodes], 0.0
    communities = list(nx.community.louvain_communities(graph, seed=seed))
    return communities, nx.community.modularity(graph, communities)

