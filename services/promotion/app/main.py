"""promotion-service: voucher. Admin tạo, khách dùng, order-service giữ/trả lượt khi đặt/huỷ đơn."""

from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field, field_validator, model_validator

from app.rules import discount, refusal
from common import database
from common.errors import ProblemError
from common.identity import current_admin, current_customer
from common.schemas import Vehicle
from common.web import create_app

SCHEMA = """
CREATE TABLE IF NOT EXISTS vouchers (
    id               INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code             TEXT NOT NULL UNIQUE,
    description      TEXT NOT NULL DEFAULT '',
    kind             TEXT NOT NULL CHECK (kind IN ('percent', 'fixed')),
    value            INTEGER NOT NULL CHECK (value > 0),
    max_discount_vnd INTEGER NOT NULL DEFAULT 0,
    min_fee_vnd      INTEGER NOT NULL DEFAULT 0,
    usage_limit      INTEGER NOT NULL DEFAULT 0,
    per_user_limit   INTEGER NOT NULL DEFAULT 1,
    vehicle          TEXT,
    expires_on       DATE,
    active           BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE IF NOT EXISTS redemptions (
    id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    voucher_id INTEGER NOT NULL REFERENCES vouchers(id),
    user_id    INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS redemptions_by_voucher ON redemptions (voucher_id, user_id);
"""


def _today() -> date:
    return datetime.now(timezone(timedelta(hours=7))).date()  # giờ Việt Nam


class NewVoucher(BaseModel):
    code: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    description: str = Field(default="", max_length=120)
    kind: Literal["percent", "fixed"]
    # percent: số phần trăm; fixed: số tiền
    value: int = Field(gt=0, le=10_000_000)
    max_discount_vnd: int = Field(default=0, ge=0, le=10_000_000)
    min_fee_vnd: int = Field(default=0, ge=0, le=10_000_000)
    usage_limit: int = Field(default=0, ge=0, le=1_000_000, description="0 là không giới hạn")
    per_user_limit: int = Field(default=1, ge=1, le=1000)
    vehicle: Vehicle | None = None
    expires_on: date | None = None

    @field_validator("code")
    @classmethod
    def uppercase(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def percent_range(self):
        if self.kind == "percent" and self.value > 100:
            raise ValueError("Phần trăm giảm tối đa là 100.")
        return self


class Voucher(NewVoucher):
    id: int
    active: bool
    used: int = 0


class Active(BaseModel):
    active: bool


class Apply(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    fee_vnd: int = Field(ge=0)
    vehicle: Vehicle


class Redeem(Apply):
    user_id: int


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init(SCHEMA)
    yield


app = create_app("promotion-service", lifespan=lifespan)

_WITH_USED = (
    "SELECT v.*, (SELECT COUNT(*) FROM redemptions r WHERE r.voucher_id = v.id) AS used FROM vouchers v "
)


def _check(db, request: Apply, user_id: int, lock: bool = False) -> tuple[dict, int]:
    """Trả về (voucher, số tiền giảm) hoặc báo lỗi vì sao không dùng được."""
    voucher = db.execute(
        "SELECT * FROM vouchers WHERE code = %s" + (" FOR UPDATE" if lock else ""), (request.code.strip().upper(),)
    ).fetchone()
    if not voucher:
        raise ProblemError(404, "Voucher not found", "Không có voucher với mã này.")
    counts = db.execute(
        "SELECT COUNT(*) AS used, COUNT(*) FILTER (WHERE user_id = %s) AS mine FROM redemptions WHERE voucher_id = %s",
        (user_id, voucher["id"]),
    ).fetchone()
    reason = refusal(voucher, request.fee_vnd, request.vehicle, counts["used"], counts["mine"], _today())
    if reason:
        raise ProblemError(409, "Voucher not applicable", reason)
    return voucher, discount(voucher, request.fee_vnd)


# --------------------------------------------------------------------------- khách


@app.get("/api/vouchers", response_model=list[Voucher])
def available(user: dict = Depends(current_customer)):
    """Voucher còn hạn, còn lượt cho chính người này."""
    with database.connect() as db:
        return db.execute(
            _WITH_USED + "WHERE v.active AND (v.expires_on IS NULL OR v.expires_on >= %s) "
            "AND (v.usage_limit = 0 OR (SELECT COUNT(*) FROM redemptions r WHERE r.voucher_id = v.id) < v.usage_limit) "
            "AND (SELECT COUNT(*) FROM redemptions r WHERE r.voucher_id = v.id AND r.user_id = %s) < v.per_user_limit "
            "ORDER BY v.id DESC",
            (_today(), user["id"]),
        ).fetchall()


@app.post("/api/vouchers/preview")
def preview(request: Apply, user: dict = Depends(current_customer)):
    with database.connect() as db:
        voucher, amount = _check(db, request, user["id"])
    return {"code": voucher["code"], "discount_vnd": amount}


# --------------------------------------------------------------------------- admin


@app.get("/api/admin/vouchers", response_model=list[Voucher], dependencies=[Depends(current_admin)])
def all_vouchers():
    with database.connect() as db:
        return db.execute(_WITH_USED + "ORDER BY v.id DESC").fetchall()


@app.post("/api/admin/vouchers", response_model=Voucher, status_code=201, dependencies=[Depends(current_admin)])
def create(body: NewVoucher):
    values = body.model_dump()
    try:
        with database.connect() as db:
            return db.execute(
                f"INSERT INTO vouchers ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) RETURNING *",
                tuple(values.values()),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise ProblemError(409, "Code taken", "Mã voucher này đã tồn tại.") from None


@app.patch("/api/admin/vouchers/{voucher_id}", dependencies=[Depends(current_admin)])
def toggle(voucher_id: int, body: Active):
    with database.connect() as db:
        if db.execute("UPDATE vouchers SET active = %s WHERE id = %s", (body.active, voucher_id)).rowcount != 1:
            raise ProblemError(404, "Voucher not found", "Không tìm thấy voucher.")
    return {"id": voucher_id, "active": body.active}


# --------------------------------------------------------------------------- nội bộ (gateway không mở)


@app.post("/internal/redemptions")
def redeem(request: Redeem):
    with database.connect() as db:
        # Khoá dòng voucher: hai đơn đặt cùng lúc không thể cùng lấy lượt cuối
        voucher, amount = _check(db, request, request.user_id, lock=True)
        redemption = db.execute(
            "INSERT INTO redemptions (voucher_id, user_id) VALUES (%s, %s) RETURNING id",
            (voucher["id"], request.user_id),
        ).fetchone()
    return {"id": redemption["id"], "discount_vnd": amount}


@app.delete("/internal/redemptions/{redemption_id}")
def give_back(redemption_id: int):
    with database.connect() as db:
        db.execute("DELETE FROM redemptions WHERE id = %s", (redemption_id,))
    return {}
