"""Unit tests for the type-routing helper used by entity / relationship
extraction. Pure function — no Arango connection required."""
from __future__ import annotations

from app.services.arango_graph_service import (
    ENTITY_TYPE_TO_VERTEX_COLLECTION,
    vertex_collection_for_entity,
)


def test_known_entity_types_route_to_correct_collections():
    assert vertex_collection_for_entity("person") == "persons"
    assert vertex_collection_for_entity("place") == "places"
    assert vertex_collection_for_entity("event") == "memory_events"
    assert vertex_collection_for_entity("object") == "objects"
    assert vertex_collection_for_entity("topic") == "topics"
    assert vertex_collection_for_entity("project") == "projects"
    assert vertex_collection_for_entity("phrase") == "speech_habits"
    assert vertex_collection_for_entity("emotion") == "emotions"


def test_unknown_type_falls_back_to_persons():
    assert vertex_collection_for_entity("alien") == "persons"
    assert vertex_collection_for_entity("") == "persons"
    assert vertex_collection_for_entity(None) == "persons"


def test_case_insensitive_routing():
    assert vertex_collection_for_entity("Person") == "persons"
    assert vertex_collection_for_entity("TOPIC") == "topics"


def test_mapping_is_complete_for_documented_types():
    """The mapping must cover every entity_type the LLM extractor produces.
    If a new type is added in the prompt schema, this test should fail until
    the mapping is updated too."""
    documented = {"person", "place", "event", "object", "topic", "project", "phrase", "emotion"}
    assert documented.issubset(ENTITY_TYPE_TO_VERTEX_COLLECTION.keys())
