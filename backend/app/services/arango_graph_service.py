from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.db.arango import get_arango_db


# Map of Entity.entity_type → the canonical Arango vertex collection that
# stores that type's nodes. Edge endpoints / graph traversal use these
# collections, so any new entity type added here also needs to appear in
# ArangoGraphService.VERTEX_COLLECTIONS.
ENTITY_TYPE_TO_VERTEX_COLLECTION: dict[str, str] = {
    "person": "persons",
    "place": "places",
    "event": "memory_events",
    "object": "objects",
    "topic": "topics",
    "project": "projects",
    "phrase": "speech_habits",
    "emotion": "emotions",
}


def vertex_collection_for_entity(entity_type: str | None) -> str:
    """Return the canonical vertex collection for an entity type. Falls
    back to `persons` for unknown types so we never drop an edge."""
    if not entity_type:
        return "persons"
    return ENTITY_TYPE_TO_VERTEX_COLLECTION.get(entity_type.lower(), "persons")


class ArangoGraphService:
    VERTEX_COLLECTIONS = [
        "characters",
        "persons",
        "places",
        "memory_events",
        "time_periods",
        "emotions",
        "speech_habits",
        "conflict_patterns",
        "relationship_stages",
        "objects",
        "source_artifacts",
        "memory_chunks",
        "memory_vectors",
        # Hybrid-memory vector collections — one per LTM type so we can do
        # parallel topic-scoped recalls (event / preference / entity) without
        # filtering a single mega-collection.
        "memory_events_vectors",
        "preferences_vectors",
        "entities_vectors",
        # Non-person entity types — promoted from "object" stub so graph
        # expansion can route topic/project nodes correctly.
        "topics",
        "projects",
    ]
    # Map of vector-bearing collections → storedValues we want indexed alongside
    # the embedding for cheap filtering. Used by ensure_vector_indexes().
    VECTOR_COLLECTIONS: dict[str, list[str]] = {
        "memory_vectors": ["character_id", "status", "chunk_type", "salience_score"],
        "memory_events_vectors": ["character_id", "status", "salience_score"],
        "preferences_vectors": ["character_id", "status", "subject", "polarity"],
        "entities_vectors": ["character_id", "status", "entity_type"],
    }
    EDGE_COLLECTIONS = [
        "knows",
        "mentioned_in",
        "happened_at",
        "happened_during",
        "triggered_by",
        "responded_with",
        "associated_with",
        "recalls",
        "part_of",
        "changed_into",
        "contradicts",
        "supports",
        "caused_emotion",
        "uses_phrase",
        "has_pattern",
        "has_evidence",
    ]

    _schema_ensured: bool = False

    def __init__(self) -> None:
        self.settings = get_settings()
        self.db = get_arango_db()

    def ensure_schema(self) -> None:
        if ArangoGraphService._schema_ensured:
            return
        for name in self.VERTEX_COLLECTIONS:
            if not self.db.has_collection(name):
                self.db.create_collection(name)
        self.ensure_vector_indexes()
        for name in self.EDGE_COLLECTIONS:
            if not self.db.has_collection(name):
                self.db.create_collection(name, edge=True)

        if not self.db.has_graph(self.settings.arango_graph_name):
            graph = self.db.create_graph(self.settings.arango_graph_name)
        else:
            graph = self.db.graph(self.settings.arango_graph_name)

        for edge in self.EDGE_COLLECTIONS:
            if not graph.has_edge_definition(edge):
                graph.create_edge_definition(
                    edge_collection=edge,
                    from_vertex_collections=self.VERTEX_COLLECTIONS,
                    to_vertex_collections=self.VERTEX_COLLECTIONS,
                )
        ArangoGraphService._schema_ensured = True

    def ensure_vector_indexes(self) -> None:
        """Add a cosine-similarity vector index to every LTM vector collection
        once. Each collection gets its own index name so we can update
        storedValues per-collection without conflict."""
        for name, stored in self.VECTOR_COLLECTIONS.items():
            self._ensure_vector_index_on(name, stored)

    # Back-compat alias for any external callers.
    ensure_vector_index = ensure_vector_indexes

    def _ensure_vector_index_on(self, collection_name: str, stored_values: list[str]) -> None:
        try:
            collection = self.db.collection(collection_name)
        except Exception:
            return
        index_name = f"idx_{collection_name}_embedding_cosine"
        try:
            indexes = collection.indexes()
            if any(index.get("name") == index_name for index in indexes):
                return
            collection.add_index(
                {
                    "type": "vector",
                    "name": index_name,
                    "fields": ["embedding"],
                    "sparse": True,
                    "storedValues": stored_values,
                    "params": {
                        "metric": "cosine",
                        "dimension": self.settings.arango_vector_dimension,
                        "nLists": 1,
                    },
                }
            )
        except Exception:
            return

    def upsert_memory_vector(self, document: dict[str, Any]) -> dict:
        self.ensure_schema()
        collection = self.db.collection(self.settings.arango_vector_collection)
        key = document.get("_key") or document.get("memory_chunk_id")
        if not key:
            raise ValueError("memory vector document requires _key or memory_chunk_id")
        document["_key"] = str(key)
        return collection.insert(document, overwrite=True)

    # ── Per-LTM-type vector helpers ──────────────────────────────────────────
    # All three follow the same pattern as upsert_memory_vector — distinct
    # collection per type so that vector_search_events / _preferences /
    # _entities can scope their ANN queries without needing a status filter.

    def _upsert_to(self, collection_name: str, document: dict[str, Any], key_field: str) -> dict:
        self.ensure_schema()
        key = document.get("_key") or document.get(key_field)
        if not key:
            raise ValueError(f"{collection_name} document requires _key or {key_field}")
        document["_key"] = str(key)
        return self.db.collection(collection_name).insert(document, overwrite=True)

    def upsert_event_vector(self, document: dict[str, Any]) -> dict:
        return self._upsert_to("memory_events_vectors", document, "memory_event_id")

    def upsert_preference_vector(self, document: dict[str, Any]) -> dict:
        return self._upsert_to("preferences_vectors", document, "preference_id")

    def upsert_entity_vector(self, document: dict[str, Any]) -> dict:
        return self._upsert_to("entities_vectors", document, "entity_id")

    def upsert_vertex(self, collection_name: str, document: dict[str, Any]) -> dict:
        self.ensure_schema()
        if "_key" not in document:
            raise ValueError("vertex document requires _key")
        document["_key"] = str(document["_key"])
        collection = self.db.collection(collection_name)
        return collection.insert(document, overwrite=True)

    def upsert_edge(
        self,
        edge_collection: str,
        from_id: str,
        to_id: str,
        payload: dict | None = None,
    ) -> dict:
        self.ensure_schema()
        key = f"{from_id}__{to_id}".replace("/", "_")
        doc = {"_key": key, "_from": from_id, "_to": to_id, **(payload or {})}
        collection = self.db.collection(edge_collection)
        return collection.insert(doc, overwrite=True)

    def vector_search(
        self,
        character_id: str,
        query_embedding: list[float],
        limit: int = 30,
        n_probe: int = 20,
        collection: str | None = None,
    ) -> list[dict]:
        """ANN cosine search inside a per-character vector collection.

        Defaults to the legacy chunk collection (settings.arango_vector_collection)
        for back-compat with existing callers. New callers can pass
        memory_events_vectors / preferences_vectors / entities_vectors via the
        helper wrappers below.
        """
        self.ensure_schema()
        col = collection or self.settings.arango_vector_collection
        ann_aql = """
        FOR doc IN @@collection
          FILTER doc.character_id == @character_id
          FILTER doc.status == "active"
          LET similarity = APPROX_NEAR_COSINE(doc.embedding, @query_embedding, { nProbe: @n_probe })
          SORT similarity DESC
          LIMIT @limit
          RETURN MERGE(doc, { similarity })
        """
        try:
            cursor = self.db.aql.execute(
                ann_aql,
                bind_vars={
                    "@collection": col,
                    "character_id": character_id,
                    "query_embedding": query_embedding,
                    "n_probe": n_probe,
                    "limit": limit,
                },
            )
            return list(cursor)
        except Exception:
            # ANN index not yet trained (too few docs) — fall back to brute force
            brute_aql = """
            FOR doc IN @@collection
              FILTER doc.character_id == @character_id
              FILTER doc.status == "active"
              LET similarity = COSINE_SIMILARITY(doc.embedding, @query_embedding)
              SORT similarity DESC
              LIMIT @limit
              RETURN MERGE(doc, { similarity })
            """
            cursor = self.db.aql.execute(
                brute_aql,
                bind_vars={
                    "@collection": col,
                    "character_id": character_id,
                    "query_embedding": query_embedding,
                    "limit": limit,
                },
            )
            return list(cursor)

    def vector_search_events(
        self, character_id: str, query_embedding: list[float], limit: int = 6, n_probe: int = 20
    ) -> list[dict]:
        return self.vector_search(
            character_id, query_embedding, limit=limit, n_probe=n_probe,
            collection="memory_events_vectors",
        )

    def vector_search_preferences(
        self, character_id: str, query_embedding: list[float], limit: int = 4, n_probe: int = 20
    ) -> list[dict]:
        return self.vector_search(
            character_id, query_embedding, limit=limit, n_probe=n_probe,
            collection="preferences_vectors",
        )

    def vector_search_entities(
        self, character_id: str, query_embedding: list[float], limit: int = 6, n_probe: int = 20
    ) -> list[dict]:
        return self.vector_search(
            character_id, query_embedding, limit=limit, n_probe=n_probe,
            collection="entities_vectors",
        )

    def find_similar(
        self,
        collection: str,
        character_id: str,
        embedding: list[float],
        threshold: float = 0.9,
        limit: int = 1,
        exclude_key: str | None = None,
    ) -> dict | None:
        """Return the highest-similarity existing vector if its cosine
        similarity meets `threshold`. Used by the LTM merge path:
        before persisting a new event/preference, check if a near-duplicate
        already exists and merge into it instead of creating a fresh row.

        Returns None when no match clears the threshold or when the index is
        unavailable. Brute-force fallback mirrors vector_search() so behaviour
        stays consistent before the ANN index is trained."""
        self.ensure_schema()
        ann_aql = """
        FOR doc IN @@collection
          FILTER doc.character_id == @character_id
          FILTER doc.status == "active"
          FILTER @exclude_key == null OR doc._key != @exclude_key
          LET similarity = APPROX_NEAR_COSINE(doc.embedding, @embedding, { nProbe: 20 })
          FILTER similarity >= @threshold
          SORT similarity DESC
          LIMIT @limit
          RETURN MERGE(doc, { similarity })
        """
        try:
            cursor = self.db.aql.execute(
                ann_aql,
                bind_vars={
                    "@collection": collection,
                    "character_id": character_id,
                    "embedding": embedding,
                    "exclude_key": exclude_key,
                    "threshold": threshold,
                    "limit": limit,
                },
            )
            results = list(cursor)
        except Exception:
            try:
                brute_aql = """
                FOR doc IN @@collection
                  FILTER doc.character_id == @character_id
                  FILTER doc.status == "active"
                  FILTER @exclude_key == null OR doc._key != @exclude_key
                  LET similarity = COSINE_SIMILARITY(doc.embedding, @embedding)
                  FILTER similarity >= @threshold
                  SORT similarity DESC
                  LIMIT @limit
                  RETURN MERGE(doc, { similarity })
                """
                cursor = self.db.aql.execute(
                    brute_aql,
                    bind_vars={
                        "@collection": collection,
                        "character_id": character_id,
                        "embedding": embedding,
                        "exclude_key": exclude_key,
                        "threshold": threshold,
                        "limit": limit,
                    },
                )
                results = list(cursor)
            except Exception:
                return None
        return results[0] if results else None

    def expand_related(
        self, memory_chunk_id: str, character_id: str, depth: int = 2, limit: int = 20
    ) -> list[dict]:
        self.ensure_schema()
        aql = """
        FOR v, e, p IN 1..@depth ANY @start GRAPH @graph_name
          FILTER v.character_id == @character_id
          LIMIT @limit
          RETURN { vertex: v, edge: e, path: p }
        """
        cursor = self.db.aql.execute(
            aql,
            bind_vars={
                "start": f"memory_chunks/{memory_chunk_id}",
                "graph_name": self.settings.arango_graph_name,
                "character_id": character_id,
                "depth": depth,
                "limit": limit,
            },
        )
        return list(cursor)

    def graph_overview(self, character_id: str, limit: int = 80) -> dict:
        """Return real-entity nodes (persons / places / events / phrases /
        emotions) plus the typed edges between them. memory_chunks are
        deliberately excluded — they're 9k+ raw text fragments and would
        crowd out the actual graph nodes the user cares about. Edge
        records merge in `relation_type` / `strength` from postgres
        memory_relationships so the frontend can label them.
        """
        self.ensure_schema()
        # Set canonical `entity_type` so the frontend can group by type.
        # Also expose `name` as a fallback for nodes that have title/display_name.
        nodes_aql = """
        FOR v IN UNION_DISTINCT(
          (FOR p IN persons FILTER p.character_id == @character_id
            RETURN MERGE(p, {entity_type: 'person', name: p.canonical_name})),
          (FOR pl IN places FILTER pl.character_id == @character_id
            RETURN MERGE(pl, {entity_type: 'place', name: pl.canonical_name})),
          (FOR ev IN memory_events FILTER ev.character_id == @character_id
            RETURN MERGE(ev, {entity_type: 'event',
                              name: ev.canonical_name || ev.title})),
          (FOR sp IN speech_habits FILTER sp.character_id == @character_id
            RETURN MERGE(sp, {entity_type: 'phrase', name: sp.canonical_name})),
          (FOR em IN emotions FILTER em.character_id == @character_id
            RETURN MERGE(em, {entity_type: 'emotion', name: em.canonical_name}))
        )
        LIMIT @limit
        RETURN v
        """
        # Pull only meaningful edges:
        #  - associated_with rows that have a relation_type (LLM-extracted
        #    entity↔entity relationships from RelationshipExtractionService),
        #    skipping the bookkeeping `characters/* → entity/*` edges that
        #    GraphBuildService writes for every entity (those flood the
        #    edge list and have no relation_type / strength).
        #  - mentioned_in rows where both endpoints are real entities.
        edges_aql = """
        FOR e IN UNION_DISTINCT(
          (FOR x IN associated_with
             FILTER x.character_id == @character_id
                AND x.relation_type != null
                AND NOT STARTS_WITH(x._from, 'characters/')
                AND NOT STARTS_WITH(x._to, 'characters/')
             RETURN x),
          (FOR x IN mentioned_in
             FILTER x.character_id == @character_id
                AND NOT STARTS_WITH(x._from, 'characters/')
                AND NOT STARTS_WITH(x._to, 'characters/')
                AND NOT STARTS_WITH(x._from, 'memory_chunks/')
                AND NOT STARTS_WITH(x._to, 'memory_chunks/')
             RETURN x)
        )
        LIMIT @limit
        RETURN e
        """
        # Fetch real entity↔entity edges first so we can pin their
        # endpoints into the node slice. Without this the LIMIT could drop
        # the very entities the edges reference and the frontend would
        # render an edge-less graph.
        raw_edges = list(
            self.db.aql.execute(
                edges_aql, bind_vars={"character_id": character_id, "limit": limit * 4}
            )
        )
        anchor_ids: set[str] = set()
        for e in raw_edges:
            f, t = e.get("_from"), e.get("_to")
            if f:
                anchor_ids.add(f)
            if t:
                anchor_ids.add(t)

        all_nodes = list(
            self.db.aql.execute(
                nodes_aql, bind_vars={"character_id": character_id, "limit": 1000}
            )
        )
        # Prioritise nodes that anchor an edge, then fill up to `limit` with
        # standalone high-confidence nodes for context.
        anchored = [n for n in all_nodes if n.get("_id") in anchor_ids]
        unanchored = [n for n in all_nodes if n.get("_id") not in anchor_ids]
        unanchored.sort(key=lambda n: -(n.get("confidence") or 0))
        nodes = anchored + unanchored[: max(0, limit - len(anchored))]
        # Cap at limit even if too many anchored (edge case for dense graphs).
        nodes = nodes[:max(limit, len(anchored))]

        node_ids = {n.get("_id") for n in nodes}
        edges = [
            e for e in raw_edges
            if e.get("_from") in node_ids and e.get("_to") in node_ids
        ]
        return {"nodes": nodes, "edges": edges}

    def delete_character_data(self, character_id: str) -> dict:
        """Remove all vertices/edges tagged with this character_id across all collections."""
        self.ensure_schema()
        removed = {"vertices": 0, "edges": 0}
        for col in self.EDGE_COLLECTIONS:
            cursor = self.db.aql.execute(
                f"FOR e IN {col} FILTER e.character_id == @cid REMOVE e IN {col} RETURN OLD",
                bind_vars={"cid": character_id},
            )
            removed["edges"] += sum(1 for _ in cursor)
        for col in self.VERTEX_COLLECTIONS:
            if col == "characters":
                cursor = self.db.aql.execute(
                    f"FOR v IN {col} FILTER v._key == @cid REMOVE v IN {col} RETURN OLD",
                    bind_vars={"cid": character_id},
                )
            else:
                cursor = self.db.aql.execute(
                    f"FOR v IN {col} FILTER v.character_id == @cid REMOVE v IN {col} RETURN OLD",
                    bind_vars={"cid": character_id},
                )
            removed["vertices"] += sum(1 for _ in cursor)
        return removed

    def graph_search(self, character_id: str, q: str, limit: int = 30) -> dict:
        self.ensure_schema()
        aql = """
        LET pattern = CONCAT('%', LOWER(@q), '%')
        FOR v IN UNION_DISTINCT(
          (FOR p IN persons FILTER p.character_id == @character_id AND LIKE(LOWER(p.canonical_name), pattern) RETURN MERGE(p, {_type:'person'})),
          (FOR pl IN places FILTER pl.character_id == @character_id AND LIKE(LOWER(pl.canonical_name), pattern) RETURN MERGE(pl, {_type:'place'})),
          (FOR ev IN memory_events FILTER ev.character_id == @character_id AND LIKE(LOWER(ev.canonical_name), pattern) RETURN MERGE(ev, {_type:'event'})),
          (FOR mc IN memory_chunks FILTER mc.character_id == @character_id AND LIKE(LOWER(mc.content), pattern) RETURN MERGE(mc, {_type:'memory_chunk'}))
        )
        LIMIT @limit
        RETURN v
        """
        nodes = list(
            self.db.aql.execute(
                aql, bind_vars={"character_id": character_id, "q": q, "limit": limit}
            )
        )
        return {"nodes": nodes, "edges": []}
