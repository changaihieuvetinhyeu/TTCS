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
);

CREATE INDEX IF NOT EXISTS idx_chat_audit_labels_score_updated_at
    ON chat_audit_labels (score, updated_at DESC);
