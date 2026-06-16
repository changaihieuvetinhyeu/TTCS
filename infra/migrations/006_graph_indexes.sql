CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_normalized_type
ON entities (normalized_name, entity_type);

CREATE UNIQUE INDEX IF NOT EXISTS idx_relations_unique_edge
ON relations (source_entity_id, target_entity_id, relation_type, evidence_chunk_id);

CREATE INDEX IF NOT EXISTS idx_chunk_entities_entity_id
ON chunk_entities (entity_id);

CREATE INDEX IF NOT EXISTS idx_relations_source
ON relations (source_entity_id);

CREATE INDEX IF NOT EXISTS idx_relations_target
ON relations (target_entity_id);