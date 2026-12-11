SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    id   INTEGER PRIMARY KEY CHECK (id = 1),
    data JSONB NOT NULL
);
INSERT INTO settings VALUES (1, '{}') ON CONFLICT (id) DO NOTHING;

-- Hàng đợi nổ đơn của từng đơn, giữ lại để admin xem vì sao ai được mời
CREATE TABLE IF NOT EXISTS queues (
    order_id   INTEGER PRIMARY KEY,
    status     TEXT NOT NULL,
    vehicle    TEXT NOT NULL,
    address    TEXT NOT NULL,
    entries    JSONB NOT NULL DEFAULT '[]',
    matrix     JSONB NOT NULL DEFAULT '{}',
    built_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE queues ADD COLUMN IF NOT EXISTS pickup JSONB NOT NULL DEFAULT '{}';
"""
