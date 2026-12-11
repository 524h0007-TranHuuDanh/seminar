"""Database riêng của order-service. Không đọc bảng của service khác: tên, số điện thoại tài xế
được chép vào đơn lúc nhận."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending',
    vehicle      TEXT NOT NULL,
    distance_km  DOUBLE PRECISION NOT NULL,
    duration_min INTEGER NOT NULL,
    fee_vnd      INTEGER NOT NULL,
    stops        JSONB NOT NULL,
    keep_order   BOOLEAN NOT NULL DEFAULT FALSE,
    done         JSONB NOT NULL DEFAULT '[]',
    driver_id    INTEGER,
    driver_name  TEXT,
    driver_phone TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Cột thêm sau: viết dạng ALTER để database đã chạy bản cũ cũng được nâng cấp
ALTER TABLE orders ADD COLUMN IF NOT EXISTS failed JSONB NOT NULL DEFAULT '[]';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS voucher_code TEXT;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS redemption_id INTEGER;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS discount_vnd INTEGER NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS rating INTEGER CHECK (rating BETWEEN 1 AND 5);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS rating_comment TEXT NOT NULL DEFAULT '';
ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_status_check;
ALTER TABLE orders ADD CONSTRAINT orders_status_check
    CHECK (status IN ('pending', 'accepted', 'delivering', 'completed', 'failed', 'cancelled'));

CREATE INDEX IF NOT EXISTS orders_by_user ON orders (user_id, id DESC);
CREATE INDEX IF NOT EXISTS orders_by_driver ON orders (driver_id, status);
CREATE INDEX IF NOT EXISTS orders_pending ON orders (vehicle, id) WHERE status = 'pending';

-- Lịch sử trạng thái: khách xem tiến trình và nhận thông báo từ đây
CREATE TABLE IF NOT EXISTS order_events (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id   INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    message    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_by_order ON order_events (order_id, id);

-- Tài xế đã từ chối (hoặc bỏ) đơn nào thì không thấy lại đơn đó
CREATE TABLE IF NOT EXISTS order_rejections (
    order_id   INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    driver_id  INTEGER NOT NULL,
    reason     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, driver_id)
);

CREATE TABLE IF NOT EXISTS driver_positions (
    driver_id INTEGER PRIMARY KEY,
    lat       DOUBLE PRECISION NOT NULL,
    lng       DOUBLE PRECISION NOT NULL
);

-- Thứ tự đi hiện tại của mỗi tài xế, tracking-service đọc để cho xe chạy
CREATE TABLE IF NOT EXISTS driver_plans (
    driver_id INTEGER PRIMARY KEY,
    vehicle   TEXT NOT NULL,
    mode      TEXT NOT NULL DEFAULT 'distance',
    steps     JSONB NOT NULL DEFAULT '[]'
);
-- Vị trí tài xế tự đặt (hoặc điểm vừa làm xong), và đã bấm chấp nhận lộ trình chưa
ALTER TABLE driver_positions ADD COLUMN IF NOT EXISTS address TEXT NOT NULL DEFAULT '';
ALTER TABLE driver_plans ADD COLUMN IF NOT EXISTS started BOOLEAN NOT NULL DEFAULT FALSE;

-- Trạng thái làm việc của tài xế. base_*: số liệu có sẵn từ trước (admin đặt để chạy thử),
-- cộng với số đếm được từ đơn thật. behavior khác 'manual' là tài xế giả lập tự phản hồi đơn.
CREATE TABLE IF NOT EXISTS drivers (
    driver_id         INTEGER PRIMARY KEY,
    online            BOOLEAN NOT NULL DEFAULT TRUE,
    behavior          TEXT NOT NULL DEFAULT 'manual',
    base_completed    INTEGER NOT NULL DEFAULT 0,
    base_failed       INTEGER NOT NULL DEFAULT 0,
    base_cancelled    INTEGER NOT NULL DEFAULT 0,
    base_rating       DOUBLE PRECISION,
    base_rating_count INTEGER NOT NULL DEFAULT 0,
    last_finished_at  TIMESTAMPTZ
);
-- 'reject': không nhận đơn được mời. 'release': đã nhận rồi bỏ, tính vào tỉ lệ huỷ.
ALTER TABLE order_rejections ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'reject';
-- Đơn đang "nổ" trên máy tài xế nào, tới lúc nào
ALTER TABLE orders ADD COLUMN IF NOT EXISTS offered_driver_id INTEGER;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS offer_expires_at TIMESTAMPTZ;
ALTER TABLE orders ADD COLUMN IF NOT EXISTS driver_plate TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN IF NOT EXISTS driver_model TEXT NOT NULL DEFAULT '';
-- Bật: đơn chỉ hiện với tài xế được mời. Tắt: mọi tài xế đúng loại xe đều thấy.
CREATE TABLE IF NOT EXISTS dispatch_switch (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    enabled BOOLEAN NOT NULL
);
INSERT INTO dispatch_switch VALUES (1, TRUE) ON CONFLICT (id) DO NOTHING;
"""
