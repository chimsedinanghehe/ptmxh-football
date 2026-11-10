from collections.abc import Iterable

import networkx as nx

from football_kg.models.entity import Entity
from football_kg.models.relation import Relation


SOCIAL_RELATIONS = {
    "TEAMMATE_OF",
    "COACHED_PLAYER",
    "ASSISTANT_TO",
    "TACTICALLY_INFLUENCED_BY",
    "REPRESENTED_BY",
    "BROKERED_TRANSFER",
    "CONFLICTED_WITH",
}
COACH_RELATIONS = {"ASSISTANT_TO", "TACTICALLY_INFLUENCED_BY"}


def social_people(entities: Iterable[Entity], relations: Iterable[Relation]) -> nx.Graph:
    graph = nx.Graph(name="social_people")
    person_ids = {entity.entity_id for entity in entities if str(entity.entity_type) == "Person"}
    graph.add_nodes_from(person_ids)
    for edge in relations:
        if (
            str(edge.relation_type) in SOCIAL_RELATIONS
            and edge.source_id in person_ids
            and edge.target_id in person_ids
        ):
            graph.add_edge(edge.source_id, edge.target_id, relation_type=str(edge.relation_type))
    return graph


def coach_influence(entities: Iterable[Entity], relations: Iterable[Relation]) -> nx.DiGraph:
    graph = nx.DiGraph(name="coach_influence")
    coaches = {entity.entity_id for entity in entities if "coach" in entity.roles}
    graph.add_nodes_from(coaches)
    for edge in relations:
        if str(edge.relation_type) in COACH_RELATIONS and {edge.source_id, edge.target_id} <= coaches:
            graph.add_edge(edge.source_id, edge.target_id, relation_type=str(edge.relation_type))
    return graph


def club_movement(entities: Iterable[Entity], relations: Iterable[Relation]) -> nx.DiGraph:
    graph = nx.DiGraph(name="club_movement")
    allowed = {"PLAYED_FOR", "LOANED_TO", "TRANSFERRED_TO", "MANAGED_CLUB"}
    for entity in entities:
        graph.add_node(entity.entity_id, entity_type=str(entity.entity_type))
    for edge in relations:
        if str(edge.relation_type) in allowed:
            graph.add_edge(edge.source_id, edge.target_id, relation_type=str(edge.relation_type))
    return graph
