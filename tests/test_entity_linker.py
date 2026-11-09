from football_kg.models.entity import Entity
from football_kg.nlp.entity_linker import DictionaryEntityLinker
from football_kg.nlp.pipeline import load_nlp


def test_longest_alias_wins() -> None:
    entities = [
        Entity(entity_id="a", entity_type="Person", name="Alex", roles=["player"]),
        Entity(entity_id="b", entity_type="Person", name="Alex Smith", roles=["coach"]),
    ]
    linked = DictionaryEntityLinker(load_nlp(), entities).link("Alex Smith coached today.")
    assert [item.entity_id for item in linked] == ["b"]


def test_same_alias_for_two_people_is_left_unresolved() -> None:
    entities = [
        Entity(entity_id="a", entity_type="Person", name="Alex", roles=["player"]),
        Entity(entity_id="b", entity_type="Person", name="Other", aliases=["Alex"], roles=["coach"]),
    ]
    linked = DictionaryEntityLinker(load_nlp(), entities).link("Alex joined a club.")
    assert linked == []

