SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    full_name     TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL,
    phone         TEXT NOT NULL DEFAULT '',
    vehicle       TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Đặt lại ràng buộc để database của bản cũ cũng nhận vai trò admin
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('customer', 'driver', 'admin'));
-- Hồ sơ tài xế: khách xem khi có người nhận đơn, admin sửa được
ALTER TABLE users ADD COLUMN IF NOT EXISTS plate TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS vehicle_model TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS vehicle_color TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL
);
"""
