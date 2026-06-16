from __future__ import annotations

import csv
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from neo4j import GraphDatabase


def parse_csv_list(value: str | None) -> set[str]:
    if not value:
        return set()
    return {item.strip().lower() for item in value.split(",") if item.strip()}


class Neo4jGraphStore:
    def __init__(self, uri: str, username: str, password: str, database: str) -> None:
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        self.database = database

    def close(self) -> None:
        self.driver.close()

    def ensure_schema(
        self,
        vector_index_name: str | None = None,
        vector_dimensions: int | None = None,
        similarity: str | None = None,
    ) -> None:
        statements = [
            "CREATE CONSTRAINT entity_key_unique IF NOT EXISTS FOR (e:Entity) REQUIRE e.entity_key IS UNIQUE",
            "CREATE INDEX entity_name_idx IF NOT EXISTS FOR (e:Entity) ON (e.name)",
            "CREATE INDEX entity_name_lc_idx IF NOT EXISTS FOR (e:Entity) ON (e.name_lc)",
            "CREATE INDEX entity_type_idx IF NOT EXISTS FOR (e:Entity) ON (e.entity_type)",
            "CREATE INDEX relation_type_idx IF NOT EXISTS FOR ()-[r:RELATION]-() ON (r.relation_type)",
            "CREATE FULLTEXT INDEX entity_name_ft IF NOT EXISTS FOR (e:Entity) ON EACH [e.name]",
            "CREATE CONSTRAINT identity_id_unique IF NOT EXISTS FOR (i:Identity) REQUIRE i.identity_id IS UNIQUE",
            "CREATE CONSTRAINT chat_session_unique IF NOT EXISTS FOR (s:ChatSession) REQUIRE s.session_id IS UNIQUE",
            "CREATE CONSTRAINT session_memory_unique IF NOT EXISTS FOR (s:SessionMemory) REQUIRE s.session_id IS UNIQUE",
            "CREATE CONSTRAINT memory_fact_key_unique IF NOT EXISTS FOR (f:MemoryFact) REQUIRE f.fact_key IS UNIQUE",
            "CREATE INDEX memory_fact_identity_idx IF NOT EXISTS FOR (f:MemoryFact) ON (f.identity_id)",
            "CREATE INDEX memory_fact_session_idx IF NOT EXISTS FOR (f:MemoryFact) ON (f.session_id)",
            "CREATE INDEX memory_fact_subject_idx IF NOT EXISTS FOR (f:MemoryFact) ON (f.subject_lc)",
            "CREATE INDEX memory_fact_predicate_idx IF NOT EXISTS FOR (f:MemoryFact) ON (f.predicate)",
            "CREATE FULLTEXT INDEX memory_fact_ft IF NOT EXISTS FOR (f:MemoryFact) ON EACH [f.statement, f.subject, f.object]",
        ]
        with self.driver.session(database=self.database) as session:
            for statement in statements:
                session.run(statement).consume()

    def ensure_umls_schema(self) -> None:
        statements = [
            "CREATE CONSTRAINT umls_concept_cui_unique IF NOT EXISTS FOR (c:UmlsConcept) REQUIRE c.cui IS UNIQUE",
            "CREATE CONSTRAINT umls_term_aui_unique IF NOT EXISTS FOR (t:UmlsTerm) REQUIRE t.aui IS UNIQUE",
            "CREATE CONSTRAINT umls_semtype_tui_unique IF NOT EXISTS FOR (s:SemanticType) REQUIRE s.tui IS UNIQUE",
            "CREATE INDEX umls_concept_pref_name_idx IF NOT EXISTS FOR (c:UmlsConcept) ON (c.preferred_name)",
            "CREATE INDEX umls_concept_pref_name_lc_idx IF NOT EXISTS FOR (c:UmlsConcept) ON (c.preferred_name_lc)",
            "CREATE INDEX umls_term_str_lc_idx IF NOT EXISTS FOR (t:UmlsTerm) ON (t.str_lc)",
            "CREATE INDEX umls_term_lang_idx IF NOT EXISTS FOR (t:UmlsTerm) ON (t.lat)",
            "CREATE INDEX umls_term_sab_idx IF NOT EXISTS FOR (t:UmlsTerm) ON (t.sab)",
            "CREATE INDEX umls_relation_rel_idx IF NOT EXISTS FOR ()-[r:UMLS_REL]-() ON (r.rel)",
            "CREATE INDEX umls_relation_rela_idx IF NOT EXISTS FOR ()-[r:UMLS_REL]-() ON (r.rela)",
            "CREATE FULLTEXT INDEX umls_concept_ft IF NOT EXISTS FOR (c:UmlsConcept) ON EACH [c.preferred_name]",
            "CREATE FULLTEXT INDEX umls_term_ft IF NOT EXISTS FOR (t:UmlsTerm) ON EACH [t.str]",
        ]
        with self.driver.session(database=self.database) as session:
            for statement in statements:
                session.run(statement).consume()

    def wipe(self) -> None:
        with self.driver.session(database=self.database) as session:
            session.run("MATCH (n) DETACH DELETE n").consume()

    def import_core_kg(
        self,
        *,
        csv_path: str,
        batch_size: int = 5000,
        allowed_entity_types: set[str] | None = None,
        allowed_relations: set[str] | None = None,
    ) -> dict[str, int]:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"KG CSV not found: {csv_path}")

        allowed_entity_types = {
            item.lower() for item in (allowed_entity_types or set())
        }
        allowed_relations = {item.lower() for item in (allowed_relations or set())}

        total_rows = 0
        imported_rows = 0
        unique_entities: set[str] = set()
        unique_relations: set[tuple[str, str, str]] = set()
        batch: list[dict[str, Any]] = []

        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                total_rows += 1
                transformed = self._transform_row(
                    row,
                    allowed_entity_types=allowed_entity_types,
                    allowed_relations=allowed_relations,
                )
                if transformed is None:
                    continue

                imported_rows += 1
                unique_entities.add(transformed["source_key"])
                unique_entities.add(transformed["target_key"])
                unique_relations.add(
                    (
                        transformed["source_key"],
                        transformed["relation_type"],
                        transformed["target_key"],
                    )
                )
                batch.append(transformed)
                if len(batch) >= batch_size:
                    self._batch_upsert_core_rows(batch)
                    batch.clear()

        if batch:
            self._batch_upsert_core_rows(batch)

        return {
            "rows_seen": total_rows,
            "rows_imported": imported_rows,
            "entities": len(unique_entities),
            "relations": len(unique_relations),
        }

    def find_anchor_entities(
        self,
        search_terms: list[str],
        limit: int = 8,
        include_prefixes: list[str] | None = None,
        exclude_prefixes: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        terms = sorted(
            {term.strip().lower() for term in search_terms if term and term.strip()}
        )
        if not terms:
            return []
        include_prefixes = [
            item.strip().lower()
            for item in (include_prefixes or [])
            if item and item.strip()
        ]
        exclude_prefixes = [
            item.strip().lower()
            for item in (exclude_prefixes or [])
            if item and item.strip()
        ]

        query = """
        UNWIND $terms AS term
        CALL db.index.fulltext.queryNodes('entity_name_ft', term) YIELD node, score
        WITH node AS e, term, score
        WHERE (size($include_prefixes) = 0 OR any(prefix IN $include_prefixes WHERE e.entity_key STARTS WITH prefix))
          AND none(prefix IN $exclude_prefixes WHERE e.entity_key STARTS WITH prefix)
        WITH e, max(
            score + CASE
                WHEN e.name_lc = term THEN 5.0
                WHEN e.name_lc STARTS WITH term OR term STARTS WITH e.name_lc THEN 3.0
                WHEN e.name_lc CONTAINS term OR term CONTAINS e.name_lc THEN 1.5
                ELSE 0.0
            END
        ) AS match_score
        RETURN
            e.entity_key AS entity_key,
            e.name AS name,
            e.entity_type AS entity_type,
            match_score + CASE WHEN e.entity_type = 'disease' THEN 0.75 ELSE 0 END AS score
        ORDER BY score DESC, size(e.name_lc) ASC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(
                query,
                terms=terms,
                limit=limit,
                include_prefixes=include_prefixes,
                exclude_prefixes=exclude_prefixes,
            )
            return [record.data() for record in rows]

    def upsert_memory_facts(
        self,
        *,
        identity_id: str,
        session_id: str | None,
        facts: list[dict[str, Any]],
    ) -> int:
        cleaned_identity_id = (identity_id or "").strip()
        cleaned_session_id = (session_id or "").strip()
        if not cleaned_identity_id or not facts:
            return 0

        normalized_facts: list[dict[str, Any]] = []
        for fact in facts:
            subject = str(fact.get("subject") or "").strip()
            predicate = str(fact.get("predicate") or "").strip().lower().replace(" ", "_")
            object_value = str(fact.get("object") or "").strip()
            statement = str(fact.get("statement") or "").strip()
            if not subject or not predicate or not object_value or not statement:
                continue
            confidence = float(fact.get("confidence") or 0.0)
            fact_key = hashlib.sha1(
                f"{cleaned_identity_id}|{subject.lower()}|{predicate}|{object_value.lower()}".encode(
                    "utf-8"
                )
            ).hexdigest()
            normalized_facts.append(
                {
                    "fact_key": fact_key,
                    "subject": subject,
                    "subject_lc": subject.lower(),
                    "predicate": predicate,
                    "object": object_value,
                    "object_lc": object_value.lower(),
                    "statement": statement,
                    "statement_lc": statement.lower(),
                    "confidence": max(0.0, min(confidence, 1.0)),
                }
            )

        if not normalized_facts:
            return 0

        query = """
        MERGE (i:Identity {identity_id: $identity_id})
        SET i.updated_at = datetime($now),
            i.created_at = coalesce(i.created_at, datetime($now))
        WITH i
        UNWIND $facts AS fact
        MERGE (f:MemoryFact {fact_key: fact.fact_key})
        SET f.identity_id = $identity_id,
            f.session_id = $session_id,
            f.subject = fact.subject,
            f.subject_lc = fact.subject_lc,
            f.predicate = fact.predicate,
            f.object = fact.object,
            f.object_lc = fact.object_lc,
            f.statement = fact.statement,
            f.statement_lc = fact.statement_lc,
            f.confidence = fact.confidence,
            f.last_session_id = CASE
                WHEN $session_id = '' THEN coalesce(f.last_session_id, '')
                ELSE $session_id
            END,
            f.updated_at = datetime($now),
            f.created_at = coalesce(f.created_at, datetime($now))
        MERGE (i)-[:HAS_FACT]->(f)
        FOREACH (_ IN CASE WHEN $session_id <> '' THEN [1] ELSE [] END |
            MERGE (s:ChatSession {session_id: $session_id})
            SET s.identity_id = $identity_id,
                s.updated_at = datetime($now),
                s.created_at = coalesce(s.created_at, datetime($now))
            MERGE (s)-[:BELONGS_TO]->(i)
            MERGE (s)-[:OBSERVED_FACT]->(f)
        )
        RETURN count(f) AS count
        """
        with self.driver.session(database=self.database) as session:
            record = session.run(
                query,
                identity_id=cleaned_identity_id,
                session_id=cleaned_session_id,
                facts=normalized_facts,
                now=datetime.now(timezone.utc).isoformat(),
            ).single()
            return int((record or {}).get("count") or 0)

    def find_memory_facts(
        self,
        *,
        query_text: str,
        identity_id: str | None,
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        cleaned_query = " ".join((query_text or "").strip().split())
        cleaned_identity_id = (identity_id or "").strip()
        if not cleaned_query or not cleaned_identity_id:
            return []

        cypher = """
        MATCH (identity:Identity {identity_id: $identity_id})
        CALL db.index.fulltext.queryNodes('memory_fact_ft', $query_text) YIELD node, score
        WHERE EXISTS { MATCH (identity)-[:HAS_FACT]->(node) }
        WITH node, score,
             CASE WHEN coalesce(node.statement_lc, '') CONTAINS $query_lc THEN 1.5 ELSE 0.0 END +
             CASE WHEN coalesce(node.subject_lc, '') <> '' AND $query_lc CONTAINS node.subject_lc THEN 1.0 ELSE 0.0 END +
             CASE WHEN coalesce(node.object_lc, '') <> '' AND $query_lc CONTAINS node.object_lc THEN 1.0 ELSE 0.0 END AS boost
        RETURN
            node.fact_key AS fact_key,
            node.subject AS subject,
            node.predicate AS predicate,
            node.object AS object,
            node.statement AS statement,
            node.confidence AS confidence,
            node.identity_id AS identity_id,
            node.session_id AS session_id,
            score + boost AS score
        ORDER BY score DESC, node.updated_at DESC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(
                cypher,
                query_text=cleaned_query,
                query_lc=cleaned_query.lower(),
                identity_id=cleaned_identity_id,
                limit=limit,
            )
            return [record.data() for record in rows]

    def purge_session_memory(self, *, session_id: str) -> dict[str, Any]:
        cleaned_session_id = (session_id or "").strip()
        if not cleaned_session_id:
            return {
                "session_found": False,
                "session_fact_links_removed": 0,
                "facts_deleted": 0,
                "identities_deleted": 0,
            }

        purge_query = """
        MATCH (s:ChatSession {session_id: $session_id})
        OPTIONAL MATCH (s)-[:BELONGS_TO]->(identity:Identity)
        OPTIONAL MATCH (s)-[observed:OBSERVED_FACT]->(fact:MemoryFact)
        WITH s, identity, collect(DISTINCT fact) AS facts, count(observed) AS observed_count
        DETACH DELETE s
        WITH identity, observed_count,
             [fact IN facts WHERE fact IS NOT NULL AND NOT EXISTS { MATCH (:ChatSession)-[:OBSERVED_FACT]->(fact) }] AS orphan_facts
        FOREACH (fact IN orphan_facts | DETACH DELETE fact)
        RETURN
            true AS session_found,
            observed_count AS session_fact_links_removed,
            size(orphan_facts) AS facts_deleted,
            coalesce(identity.identity_id, '') AS identity_id
        """
        cleanup_identity_query = """
        MATCH (identity:Identity {identity_id: $identity_id})
        WHERE NOT EXISTS { MATCH (identity)-[:HAS_FACT]->(:MemoryFact) }
          AND NOT EXISTS { MATCH (:ChatSession)-[:BELONGS_TO]->(identity) }
        DELETE identity
        RETURN count(identity) AS identities_deleted
        """
        with self.driver.session(database=self.database) as session:
            record = session.run(
                purge_query,
                session_id=cleaned_session_id,
            ).single()
            if record is None:
                return {
                    "session_found": False,
                    "session_fact_links_removed": 0,
                    "facts_deleted": 0,
                    "identities_deleted": 0,
                }

            payload = record.data()
            identity_id = str(payload.get("identity_id") or "").strip()
            identities_deleted = 0
            if identity_id:
                cleanup_record = session.run(
                    cleanup_identity_query,
                    identity_id=identity_id,
                ).single()
                identities_deleted = int(
                    (cleanup_record or {}).get("identities_deleted") or 0
                )
            return {
                "session_found": bool(payload.get("session_found")),
                "session_fact_links_removed": int(
                    payload.get("session_fact_links_removed") or 0
                ),
                "facts_deleted": int(payload.get("facts_deleted") or 0),
                "identities_deleted": identities_deleted,
            }

    def find_entities_mentioned_in_text(
        self,
        text: str,
        limit: int = 12,
        min_name_chars: int = 4,
        exclude_prefixes: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        query_text = " ".join((text or "").lower().split())
        if not query_text:
            return []
        exclude_prefixes = [
            item.strip().lower()
            for item in (exclude_prefixes or [])
            if item and item.strip()
        ]

        query = """
        MATCH (e:Entity)
        WHERE e.name_lc IS NOT NULL
          AND size(e.name_lc) >= $min_name_chars
          AND $query_text CONTAINS e.name_lc
          AND none(prefix IN $exclude_prefixes WHERE e.entity_key STARTS WITH prefix)
          AND NOT EXISTS {
              MATCH (longer:Entity)
              WHERE longer.entity_key <> e.entity_key
                AND longer.name_lc IS NOT NULL
                AND size(longer.name_lc) > size(e.name_lc)
                AND $query_text CONTAINS longer.name_lc
                AND longer.name_lc CONTAINS e.name_lc
                AND none(prefix IN $exclude_prefixes WHERE longer.entity_key STARTS WITH prefix)
          }
        WITH e,
            CASE WHEN e.name_lc = $query_text THEN 100.0 ELSE 0.0 END +
            size(e.name_lc) * 0.08 +
            CASE WHEN e.entity_type IN ['disease', 'effect/phenotype', 'drug', 'gene/protein'] THEN 2.0 ELSE 0.0 END AS score
        RETURN
            e.entity_key AS entity_key,
            e.name AS name,
            e.entity_type AS entity_type,
            score
        ORDER BY score DESC, size(e.name_lc) DESC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(
                query,
                query_text=query_text,
                min_name_chars=min_name_chars,
                exclude_prefixes=exclude_prefixes,
                limit=limit,
            )
            return [record.data() for record in rows]

    def fetch_ranked_relation_facts(
        self,
        *,
        anchor_keys: list[str],
        query_text: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        if not anchor_keys:
            return []
        query_lc = " ".join((query_text or "").lower().split())
        query = """
        MATCH (anchor:Entity)-[r:RELATION]-(neighbor:Entity)
        WHERE anchor.entity_key IN $anchor_keys
        WITH
            anchor,
            neighbor,
            r.relation_type AS relation_type,
            coalesce(r.display_relation, r.relation_type) AS display_relation,
            coalesce(r.source_doc, r.source_system, 'kg.csv') AS source_doc,
            collect(DISTINCT CASE WHEN startNode(r) = anchor THEN 'out' ELSE 'in' END)[0] AS direction
        WITH
            anchor,
            neighbor,
            relation_type,
            display_relation,
            source_doc,
            direction,
            CASE WHEN $query_lc CONTAINS coalesce(neighbor.name_lc, '') THEN 120.0 ELSE 0.0 END +
            CASE WHEN $query_lc CONTAINS coalesce(anchor.name_lc, '') THEN 20.0 ELSE 0.0 END +
            size(coalesce(anchor.name_lc, '')) * 0.2 +
            CASE WHEN $query_lc CONTAINS toLower(display_relation) THEN 18.0 ELSE 0.0 END +
            CASE
                WHEN $query_lc CONTAINS 'cause' AND display_relation IN ['phenotype present', 'causes', 'is caused mostly by'] THEN 14.0
                WHEN $query_lc CONTAINS 'expression' AND display_relation IN ['expression present', 'phenotype present'] THEN 14.0
                WHEN $query_lc CONTAINS 'associated' AND display_relation CONTAINS 'associated' THEN 14.0
                WHEN $query_lc CONTAINS 'treat' AND relation_type IN ['indication', 'off-label use'] THEN 14.0
                WHEN $query_lc CONTAINS 'contraindication' AND relation_type = 'contraindication' THEN 14.0
                ELSE 0.0
            END +
            CASE WHEN relation_type IN ['disease_phenotype_positive', 'indication', 'contraindication', 'drug_effect'] THEN 3.0 ELSE 0.0 END AS score
        RETURN
            anchor.entity_key AS anchor_key,
            anchor.name AS anchor_name,
            anchor.entity_type AS anchor_type,
            relation_type,
            display_relation,
            source_doc,
            neighbor.name AS neighbor_name,
            neighbor.entity_type AS neighbor_type,
            direction,
            score
        ORDER BY score DESC, size(coalesce(neighbor.name_lc, '')) ASC, anchor_name ASC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(
                query,
                anchor_keys=anchor_keys,
                query_lc=query_lc,
                limit=limit,
            )
            return [record.data() for record in rows]

    def find_umls_concepts(
        self, search_terms: list[str], limit: int = 8
    ) -> list[dict[str, Any]]:
        terms = sorted(
            {term.strip().lower() for term in search_terms if term and term.strip()}
        )
        if not terms:
            return []

        concept_query = """
        UNWIND $terms AS term
        CALL db.index.fulltext.queryNodes('umls_concept_ft', term) YIELD node, score
        WITH node AS c, term, score
        WITH c, max(
            score + CASE
                WHEN coalesce(c.preferred_name_lc, '') = term THEN 5.0
                WHEN coalesce(c.preferred_name_lc, '') STARTS WITH term OR term STARTS WITH coalesce(c.preferred_name_lc, '') THEN 3.0
                WHEN coalesce(c.preferred_name_lc, '') CONTAINS term OR term CONTAINS coalesce(c.preferred_name_lc, '') THEN 1.5
                ELSE 0.0
            END
        ) AS match_score
        RETURN
            c.cui AS entity_key,
            coalesce(c.preferred_name, c.cui) AS name,
            'umls_concept' AS entity_type,
            match_score + CASE WHEN c.has_definition THEN 0.75 ELSE 0 END AS score
        ORDER BY score DESC, size(coalesce(c.preferred_name_lc, '')) ASC
        LIMIT $limit
        """
        term_query = """
        UNWIND $terms AS term
        CALL db.index.fulltext.queryNodes('umls_term_ft', term) YIELD node, score
        WITH node AS t, term, score
        WHERE coalesce(t.lat, 'ENG') = 'ENG'
        MATCH (c:UmlsConcept)-[:HAS_TERM]->(t)
        WITH c, max(
            score + CASE
                WHEN coalesce(t.str_lc, '') = term THEN 5.0
                WHEN coalesce(t.str_lc, '') STARTS WITH term OR term STARTS WITH coalesce(t.str_lc, '') THEN 3.0
                WHEN coalesce(t.str_lc, '') CONTAINS term OR term CONTAINS coalesce(t.str_lc, '') THEN 1.5
                ELSE 0.0
            END
        ) AS match_score
        RETURN
            c.cui AS entity_key,
            coalesce(c.preferred_name, c.cui) AS name,
            'umls_concept' AS entity_type,
            match_score + CASE WHEN c.has_definition THEN 0.75 ELSE 0 END AS score
        ORDER BY score DESC, size(coalesce(c.preferred_name_lc, '')) ASC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            concept_rows = [
                record.data()
                for record in session.run(concept_query, terms=terms, limit=limit)
            ]
            term_rows = [
                record.data()
                for record in session.run(term_query, terms=terms, limit=limit)
            ]

        merged: dict[str, dict[str, Any]] = {}
        for row in concept_rows + term_rows:
            key = str(row["entity_key"])
            current = merged.get(key)
            if current is None or float(row.get("score") or 0.0) > float(
                current.get("score") or 0.0
            ):
                merged[key] = row

        return sorted(
            merged.values(),
            key=lambda item: (
                -float(item.get("score") or 0.0),
                len(str(item.get("name") or "")),
            ),
        )[:limit]

    def fetch_relation_groups(
        self,
        *,
        anchor_keys: list[str],
        allowed_relations: list[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        if not anchor_keys:
            return []
        query = """
        MATCH (anchor:Entity)-[r:RELATION]-(neighbor:Entity)
        WHERE anchor.entity_key IN $anchor_keys
          AND (size($allowed_relations) = 0 OR toLower(r.relation_type) IN $allowed_relations)
        WITH
            anchor,
            r.relation_type AS relation_type,
            coalesce(r.display_relation, r.relation_type) AS display_relation,
            collect(DISTINCT coalesce(r.source_doc, 'kg.csv')) AS source_docs,
            collect(
                DISTINCT {
                    name: neighbor.name,
                    entity_type: neighbor.entity_type,
                    direction: CASE WHEN startNode(r) = anchor THEN 'out' ELSE 'in' END
                }
            )[..10] AS neighbors,
            count(*) AS edge_count
        RETURN
            anchor.entity_key AS anchor_key,
            anchor.name AS anchor_name,
            anchor.entity_type AS anchor_type,
            relation_type,
            display_relation,
            source_docs[0] AS source_doc,
            neighbors,
            edge_count
        ORDER BY edge_count DESC, anchor_name ASC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(
                query,
                anchor_keys=anchor_keys,
                allowed_relations=[item.lower() for item in allowed_relations if item],
                limit=limit,
            )
            return [record.data() for record in rows]

    def fetch_umls_definition_rows(
        self,
        *,
        anchor_cuis: list[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        if not anchor_cuis:
            return []

        query = """
        MATCH (anchor:UmlsConcept)
        WHERE anchor.cui IN $anchor_cuis
        OPTIONAL MATCH (anchor)-[:HAS_SEMTYPE]->(s:SemanticType)
        WITH anchor, collect(DISTINCT s.name)[..5] AS semantic_types
        WHERE anchor.definition IS NOT NULL OR size(semantic_types) > 0
        RETURN
            anchor.cui AS anchor_key,
            coalesce(anchor.preferred_name, anchor.cui) AS anchor_name,
            'umls_concept' AS anchor_type,
            'definition' AS relation_type,
            CASE
                WHEN anchor.definition IS NOT NULL THEN 'definition'
                ELSE 'semantic type'
            END AS display_relation,
            coalesce(anchor.definition_source, anchor.preferred_sab, 'UMLS') AS source_doc,
            coalesce(anchor.definition, '') AS definition,
            semantic_types,
            CASE WHEN anchor.definition IS NOT NULL THEN 2 ELSE 1 END AS edge_count
        ORDER BY CASE WHEN anchor.definition IS NOT NULL THEN 0 ELSE 1 END ASC, size(coalesce(anchor.definition, '')) DESC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(query, anchor_cuis=anchor_cuis, limit=limit)
            return [record.data() for record in rows]

    def fetch_umls_relation_groups(
        self,
        *,
        anchor_cuis: list[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        if not anchor_cuis:
            return []

        query = """
        MATCH (anchor:UmlsConcept)-[r:UMLS_REL]-(neighbor:UmlsConcept)
        WHERE anchor.cui IN $anchor_cuis
        WITH
            anchor,
            coalesce(nullif(r.rela, ''), nullif(r.rel, ''), 'related_to') AS relation_type,
            collect(DISTINCT coalesce(r.sab, 'UMLS')) AS source_docs,
            collect(
                DISTINCT {
                    name: coalesce(neighbor.preferred_name, neighbor.cui),
                    entity_type: 'umls_concept',
                    direction: CASE WHEN startNode(r) = anchor THEN 'out' ELSE 'in' END
                }
            )[..10] AS neighbors,
            count(*) AS edge_count
        RETURN
            anchor.cui AS anchor_key,
            coalesce(anchor.preferred_name, anchor.cui) AS anchor_name,
            'umls_concept' AS anchor_type,
            relation_type,
            relation_type AS display_relation,
            source_docs[0] AS source_doc,
            neighbors,
            edge_count
        ORDER BY edge_count DESC, anchor_name ASC
        LIMIT $limit
        """
        with self.driver.session(database=self.database) as session:
            rows = session.run(query, anchor_cuis=anchor_cuis, limit=limit)
            return [record.data() for record in rows]

    def ping(self) -> bool:
        with self.driver.session(database=self.database) as session:
            value = session.run("RETURN 1 AS ok").single()
            return bool(value and value["ok"] == 1)

    def batch_upsert_umls_terms(self, rows: list[dict[str, Any]]) -> None:
        query = """
        UNWIND $rows AS row
        MERGE (c:UmlsConcept {cui: row.cui})
        ON CREATE SET c.created_at = timestamp()
        SET c.preferred_name = CASE
                WHEN c.preferred_name IS NULL OR row.rank > coalesce(c.preferred_rank, -1)
                THEN row.term_text
                ELSE c.preferred_name
            END,
            c.preferred_name_lc = CASE
                WHEN c.preferred_name_lc IS NULL OR row.rank > coalesce(c.preferred_rank, -1)
                THEN row.term_text_lc
                ELSE c.preferred_name_lc
            END,
            c.preferred_rank = CASE
                WHEN c.preferred_rank IS NULL OR row.rank > c.preferred_rank
                THEN row.rank
                ELSE c.preferred_rank
            END,
            c.preferred_sab = CASE
                WHEN c.preferred_sab IS NULL OR row.rank > coalesce(c.preferred_rank, -1)
                THEN row.sab
                ELSE c.preferred_sab
            END,
            c.preferred_tty = CASE
                WHEN c.preferred_tty IS NULL OR row.rank > coalesce(c.preferred_rank, -1)
                THEN row.tty
                ELSE c.preferred_tty
            END,
            c.last_seen_at = timestamp()
        MERGE (t:UmlsTerm {aui: row.aui})
        SET t.cui = row.cui,
            t.str = row.term_text,
            t.str_lc = row.term_text_lc,
            t.lat = row.lat,
            t.sab = row.sab,
            t.tty = row.tty,
            t.code = row.code,
            t.ispref = row.ispref,
            t.suppress = row.suppress,
            t.lui = row.lui,
            t.sui = row.sui
        MERGE (c)-[r:HAS_TERM]->(t)
        SET r.sab = row.sab,
            r.tty = row.tty,
            r.lat = row.lat,
            r.ispref = row.ispref
        """
        with self.driver.session(database=self.database) as session:
            session.run(query, rows=rows).consume()

    def batch_upsert_umls_semtypes(self, rows: list[dict[str, Any]]) -> None:
        query = """
        UNWIND $rows AS row
        MERGE (c:UmlsConcept {cui: row.cui})
        ON CREATE SET c.created_at = timestamp()
        SET c.last_seen_at = timestamp()
        MERGE (s:SemanticType {tui: row.tui})
        SET s.name = coalesce(row.semantic_type_name, s.name)
        MERGE (c)-[:HAS_SEMTYPE]->(s)
        """
        with self.driver.session(database=self.database) as session:
            session.run(query, rows=rows).consume()

    def batch_upsert_umls_definitions(self, rows: list[dict[str, Any]]) -> None:
        query = """
        UNWIND $rows AS row
        MERGE (c:UmlsConcept {cui: row.cui})
        ON CREATE SET c.created_at = timestamp()
        SET c.definition = CASE
                WHEN c.definition IS NULL THEN row.definition_text
                ELSE c.definition
            END,
            c.definition_source = CASE
                WHEN c.definition_source IS NULL THEN row.sab
                ELSE c.definition_source
            END,
            c.has_definition = true,
            c.last_seen_at = timestamp()
        """
        with self.driver.session(database=self.database) as session:
            session.run(query, rows=rows).consume()

    def batch_upsert_umls_relations(self, rows: list[dict[str, Any]]) -> None:
        query = """
        UNWIND $rows AS row
        MERGE (c1:UmlsConcept {cui: row.cui1})
        ON CREATE SET c1.created_at = timestamp()
        SET c1.last_seen_at = timestamp()
        MERGE (c2:UmlsConcept {cui: row.cui2})
        ON CREATE SET c2.created_at = timestamp()
        SET c2.last_seen_at = timestamp()
        MERGE (c1)-[r:UMLS_REL {relation_key: row.relation_key}]->(c2)
        SET r.rel = row.rel,
            r.rela = row.rela,
            r.sab = row.sab,
            r.sl = row.sl,
            r.rg = row.rg,
            r.dir = row.dir,
            r.suppress = row.suppress,
            r.aui1 = row.aui1,
            r.aui2 = row.aui2,
            r.stype1 = row.stype1,
            r.stype2 = row.stype2,
            r.rui = row.rui
        """
        with self.driver.session(database=self.database) as session:
            session.run(query, rows=rows).consume()

    def _batch_upsert_core_rows(self, rows: list[dict[str, Any]]) -> None:
        query = """
        UNWIND $rows AS row
        MERGE (src:Entity {entity_key: row.source_key})
        SET src.name = row.source_name,
            src.name_lc = row.source_name_lc,
            src.entity_type = row.source_type,
            src.source_system = row.source_system,
            src.source_id = row.source_id
        MERGE (tgt:Entity {entity_key: row.target_key})
        SET tgt.name = row.target_name,
            tgt.name_lc = row.target_name_lc,
            tgt.entity_type = row.target_type,
            tgt.source_system = row.target_system,
            tgt.source_id = row.target_id
        MERGE (src)-[r:RELATION {relation_type: row.relation_type}]->(tgt)
        SET r.display_relation = row.display_relation,
            r.source_system = row.relation_source
        """
        with self.driver.session(database=self.database) as session:
            session.run(query, rows=rows).consume()

    def _transform_row(
        self,
        row: dict[str, str],
        *,
        allowed_entity_types: set[str],
        allowed_relations: set[str],
    ) -> dict[str, Any] | None:
        relation = (row.get("relation") or "").strip()
        x_type = (row.get("x_type") or "").strip()
        y_type = (row.get("y_type") or "").strip()
        x_name = (row.get("x_name") or "").strip()
        y_name = (row.get("y_name") or "").strip()
        x_id = (row.get("x_id") or "").strip()
        y_id = (row.get("y_id") or "").strip()
        x_source = (row.get("x_source") or "").strip()
        y_source = (row.get("y_source") or "").strip()

        if (
            not relation
            or not x_type
            or not y_type
            or not x_name
            or not y_name
            or not x_id
            or not y_id
        ):
            return None
        if allowed_relations and relation.lower() not in allowed_relations:
            return None
        if allowed_entity_types and (
            x_type.lower() not in allowed_entity_types
            or y_type.lower() not in allowed_entity_types
        ):
            return None

        return {
            "source_key": f"{x_source.lower()}:{x_type.lower()}:{x_id.lower()}",
            "source_name": x_name,
            "source_name_lc": x_name.lower(),
            "source_type": x_type,
            "source_system": x_source,
            "source_id": x_id,
            "target_key": f"{y_source.lower()}:{y_type.lower()}:{y_id.lower()}",
            "target_name": y_name,
            "target_name_lc": y_name.lower(),
            "target_type": y_type,
            "target_system": y_source,
            "target_id": y_id,
            "relation_type": relation,
            "display_relation": (row.get("display_relation") or relation).strip(),
            "relation_source": "kg.csv",
        }
