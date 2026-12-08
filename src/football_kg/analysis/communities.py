import igraph as ig
import leidenalg
import networkx as nx


def leiden(
    graph: nx.Graph,
    seed: int = 42,
    *,
    resolution: float = 1.0,
    weight: str | None = None,
) -> tuple[list[set[str]], float]:
    if graph.number_of_edges() == 0:
        return [{node} for node in graph.nodes], 0.0
    node_ids = sorted(graph.nodes)
    node_index = {node_id: index for index, node_id in enumerate(node_ids)}
    edge_rows = sorted(
        (node_index[source], node_index[target], attributes)
        for source, target, attributes in graph.edges(data=True)
    )
    edges = [(source, target) for source, target, _ in edge_rows]
    igraph_graph = ig.Graph(n=len(node_ids), edges=edges, directed=False)
    weights = (
        [float(attributes.get(weight, 1.0)) for _, _, attributes in edge_rows]
        if weight
        else None
    )
    partition = leidenalg.find_partition(
        igraph_graph,
        leidenalg.RBConfigurationVertexPartition,
        weights=weights,
        n_iterations=-1,
        resolution_parameter=resolution,
        seed=seed,
    )
    communities = [
        {node_ids[index] for index in community}
        for community in partition
    ]
    return communities, nx.community.modularity(graph, communities, weight=weight)
