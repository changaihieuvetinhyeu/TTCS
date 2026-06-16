ALTER TABLE chunks
ADD COLUMN IF NOT EXISTS heading TEXT,
ADD COLUMN IF NOT EXISTS section_type TEXT,
ADD COLUMN IF NOT EXISTS medical_topic TEXT,
ADD COLUMN IF NOT EXISTS keywords JSONB NOT NULL DEFAULT '[]'::jsonb,
ADD COLUMN IF NOT EXISTS is_low_value BOOLEAN NOT NULL DEFAULT FALSE,
ADD COLUMN IF NOT EXISTS page_start INT,
ADD COLUMN IF NOT EXISTS page_end INT,
ADD COLUMN IF NOT EXISTS provenance JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS idx_chunks_section_type
ON chunks (section_type);

CREATE INDEX IF NOT EXISTS idx_chunks_medical_topic
ON chunks (medical_topic);

CREATE INDEX IF NOT EXISTS idx_chunks_is_low_value
ON chunks (is_low_value);

CREATE INDEX IF NOT EXISTS idx_chunks_heading
ON chunks (heading);
