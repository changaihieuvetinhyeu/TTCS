from __future__ import annotations

import json
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.chat_history import TokenCounter


class ChatArchiveStore:
    def __init__(self, database_url: str, *, encoding_name: str) -> None:
        self.database_url = database_url
        self.token_counter = TokenCounter(encoding_name)

    def ensure_schema(self) -> None:
        with psycopg.connect(self.database_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS chat_audit_labels (
                        assistant_message_id BIGINT PRIMARY KEY
                            REFERENCES chat_messages(id) ON DELETE CASCADE,
                        session_id TEXT NOT NULL,
                        score NUMERIC NOT NULL CHECK (
                            score >= 1
                            AND score <= 5
                            AND score = round(score, 1)
                        ),
                        notes TEXT,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """)
                cur.execute("""
                    ALTER TABLE chat_audit_labels
                    ADD COLUMN IF NOT EXISTS score NUMERIC
                    """)
                cur.execute("""
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_name = 'chat_audit_labels'
                              AND column_name = 'label'
                        ) THEN
                            UPDATE chat_audit_labels
                            SET score = CASE label
                                WHEN 'good' THEN 5.0
                                WHEN 'needs_review' THEN 3.0
                                WHEN 'bad' THEN 1.0
                                ELSE score
                            END
                            WHERE score IS NULL;
                            ALTER TABLE chat_audit_labels ALTER COLUMN label DROP NOT NULL;
                            ALTER TABLE chat_audit_labels DROP COLUMN label;
                        END IF;
                    END $$;
                    """)
                cur.execute("""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1
                            FROM pg_constraint
                            WHERE conname = 'chat_audit_labels_score_check'
                        ) THEN
                            ALTER TABLE chat_audit_labels
                            ADD CONSTRAINT chat_audit_labels_score_check
                            CHECK (
                                score >= 1
                                AND score <= 5
                                AND score = round(score, 1)
                            );
                        END IF;
                    END $$;
                    """)
                cur.execute(
                    "ALTER TABLE chat_audit_labels ALTER COLUMN score SET NOT NULL"
                )
                cur.execute(
                    "DROP INDEX IF EXISTS idx_chat_audit_labels_label_updated_at"
                )
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_chat_audit_labels_score_updated_at
                        ON chat_audit_labels (score, updated_at DESC)
                    """)
            conn.commit()

    def persist_turn(
        self,
        *,
        session_id: str,
        language: str | None,
        question: str,
        answer: str,
        citations: list[dict[str, Any]],
        retrieval_meta: dict[str, Any],
        tts: dict[str, Any] | None,
    ) -> None:
        user_tokens = self.token_counter.count_message("user", question)
        assistant_tokens = self.token_counter.count_message("assistant", answer)

        rows = [
            (
                session_id,
                "user",
                question,
                user_tokens,
                language or "vi",
                None,
                None,
                None,
            ),
            (
                session_id,
                "assistant",
                answer,
                assistant_tokens,
                language or "vi",
                json.dumps(citations, ensure_ascii=False),
                json.dumps(retrieval_meta, ensure_ascii=False),
                json.dumps(tts, ensure_ascii=False) if tts else None,
            ),
        ]

        with psycopg.connect(self.database_url) as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO chat_messages (
                        session_id,
                        role,
                        content,
                        token_count,
                        language,
                        citations,
                        retrieval_meta,
                        tts_payload
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
                    """,
                    rows,
                )
            conn.commit()

    def list_turns(
        self,
        *,
        limit: int,
        offset: int,
        session_id: str | None = None,
        rating_status: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        filters = ["role = 'user'", "next_role = 'assistant'"]
        params: list[Any] = []
        if session_id:
            filters.append("session_id = %s")
            params.append(session_id)
        if rating_status == "rated":
            filters.append("score IS NOT NULL")
        elif rating_status == "unrated":
            filters.append("score IS NULL")

        where_clause = " AND ".join(filters)
        query_params = [*params, limit, offset]
        count_params = [*params]

        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    WITH ordered AS (
                        SELECT
                            m.*,
                            lead(id) OVER (PARTITION BY session_id ORDER BY created_at, id) AS next_id,
                            lead(role) OVER (PARTITION BY session_id ORDER BY created_at, id) AS next_role,
                            lead(content) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer,
                            lead(token_count) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer_token_count,
                            lead(citations) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer_citations,
                            lead(retrieval_meta) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer_retrieval_meta,
                            lead(tts_payload) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer_tts_payload,
                            lead(created_at) OVER (PARTITION BY session_id ORDER BY created_at, id) AS answer_created_at
                        FROM chat_messages m
                    ),
                    turns AS (
                        SELECT
                            ordered.id AS user_message_id,
                            ordered.next_id AS assistant_message_id,
                            ordered.session_id,
                            ordered.language,
                            ordered.content AS question,
                            ordered.answer,
                            ordered.token_count AS question_token_count,
                            ordered.answer_token_count,
                            ordered.answer_citations AS citations,
                            ordered.answer_retrieval_meta AS retrieval_meta,
                            ordered.answer_tts_payload AS tts_payload,
                            ordered.created_at AS question_created_at,
                            ordered.answer_created_at,
                            audit.score,
                            audit.notes,
                            audit.updated_at AS score_updated_at,
                            ordered.role,
                            ordered.next_role
                        FROM ordered
                        LEFT JOIN chat_audit_labels audit
                            ON audit.assistant_message_id = ordered.next_id
                    )
                    SELECT
                        user_message_id,
                        assistant_message_id,
                        session_id,
                        language,
                        question,
                        answer,
                        question_token_count,
                        answer_token_count,
                        COALESCE(citations, '[]'::jsonb) AS citations,
                        COALESCE(retrieval_meta, '{{}}'::jsonb) AS retrieval_meta,
                        tts_payload,
                        question_created_at,
                        answer_created_at,
                        score,
                        notes,
                        score_updated_at
                    FROM turns
                    WHERE {where_clause}
                    ORDER BY question_created_at DESC, user_message_id DESC
                    LIMIT %s OFFSET %s
                    """,
                    query_params,
                )
                rows = [dict(row) for row in cur.fetchall()]

                cur.execute(
                    f"""
                    WITH ordered AS (
                        SELECT
                            m.*,
                            lead(id) OVER (PARTITION BY session_id ORDER BY created_at, id) AS next_id,
                            lead(role) OVER (PARTITION BY session_id ORDER BY created_at, id) AS next_role
                        FROM chat_messages m
                    ),
                    turns AS (
                        SELECT
                            ordered.*,
                            audit.score
                        FROM ordered
                        LEFT JOIN chat_audit_labels audit
                            ON audit.assistant_message_id = ordered.next_id
                    )
                    SELECT count(*) AS total
                    FROM turns
                    WHERE {where_clause}
                    """,
                    count_params,
                )
                total = int((cur.fetchone() or {}).get("total") or 0)

        return rows, total

    def score_turn(
        self,
        *,
        assistant_message_id: int,
        score: float,
        notes: str | None,
    ) -> dict[str, Any]:
        with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, session_id
                    FROM chat_messages
                    WHERE id = %s AND role = 'assistant'
                    """,
                    (assistant_message_id,),
                )
                message = cur.fetchone()
                if not message:
                    raise ValueError("assistant message not found")

                cur.execute(
                    """
                    INSERT INTO chat_audit_labels (
                        assistant_message_id,
                        session_id,
                        score,
                        notes
                    )
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (assistant_message_id)
                    DO UPDATE SET
                        score = EXCLUDED.score,
                        notes = EXCLUDED.notes,
                        updated_at = NOW()
                    RETURNING assistant_message_id, session_id, score, notes, updated_at
                    """,
                    (assistant_message_id, message["session_id"], score, notes),
                )
                row = dict(cur.fetchone() or {})
            conn.commit()

        return row
