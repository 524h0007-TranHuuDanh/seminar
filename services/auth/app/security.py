"""Mật khẩu băm PBKDF2-SHA256. Token phiên ngẫu nhiên nằm trong cookie HttpOnly +
SameSite=Lax; DB chỉ lưu bản băm của token."""

import hashlib
import hmac
import os
import secrets

import psycopg
from fastapi import Request, Response

from common import database
from common.errors import ProblemError

COOKIE = "session"
ITERATIONS = 600_000
TTL_SECONDS = int(os.environ.get("SESSION_TTL_HOURS", "72")) * 3600
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
_PUBLIC = "id, username, full_name, role, phone, vehicle, plate, vehicle_model, vehicle_color, created_at"
_PROFILE = ("full_name", "phone", "vehicle", "plate", "vehicle_model", "vehicle_color")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{ITERATIONS}:{salt.hex()}:{digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    iterations, salt, expected = encoded.split(":")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


# Băm giả để đăng nhập sai username tốn thời gian như sai mật khẩu
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def create_user(
    username: str, password: str, full_name: str, role: str = "customer", phone: str = "", vehicle: str | None = None
) -> dict:
    try:
        with database.connect() as db:
            return db.execute(
                "INSERT INTO users (username, full_name, password_hash, role, phone, vehicle) "
                f"VALUES (%s, %s, %s, %s, %s, %s) RETURNING {_PUBLIC}",
                (username, full_name, hash_password(password), role, phone, vehicle),
            ).fetchone()
    except psycopg.errors.UniqueViolation:
        raise ProblemError(409, "Username taken", "Tên đăng nhập này đã có người dùng.") from None


def check_credentials(username: str, password: str) -> dict:
    with database.connect() as db:
        row = db.execute("SELECT * FROM users WHERE username = %s", (username,)).fetchone()
    ok = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
    if not (row and ok):
        raise ProblemError(401, "Invalid credentials", "Sai tên đăng nhập hoặc mật khẩu.")
    return row


def get_user(user_id: int) -> dict:
    with database.connect() as db:
        row = db.execute(f"SELECT {_PUBLIC} FROM users WHERE id = %s", (user_id,)).fetchone()
    if row is None:
        raise ProblemError(404, "User not found", "Không tìm thấy người dùng.")
    return row


def list_drivers() -> list[dict]:
    with database.connect() as db:
        return db.execute(f"SELECT {_PUBLIC} FROM users WHERE role = 'driver' ORDER BY id").fetchall()


def update_driver(user_id: int, changes: dict) -> dict:
    # Tên cột lấy từ danh sách cố định, giá trị truyền bằng tham số
    columns = [name for name in _PROFILE if changes.get(name) is not None]
    with database.connect() as db:
        if columns:
            db.execute(
                f"UPDATE users SET {', '.join(f'{name} = %s' for name in columns)} "
                "WHERE id = %s AND role = 'driver'",
                (*(changes[name] for name in columns), user_id),
            )
        row = db.execute(f"SELECT {_PUBLIC} FROM users WHERE id = %s AND role = 'driver'", (user_id,)).fetchone()
    if row is None:
        raise ProblemError(404, "Driver not found", "Không tìm thấy tài xế.")
    return row


def seed_demo_users() -> None:
    """demo / demo123 (khách), taixe / taixe123 (tài xế xe máy), admin / admin123 (quản trị)."""
    demos = [
        ("admin", "admin123", "Quản trị viên", "admin"),
        ("demo", "demo123", "Khách dùng thử"),
        ("taixe", "taixe123", "Tài xế dùng thử", "driver", "0900000000", "bike"),
    ]
    for account in demos:
        with database.connect() as db:
            exists = db.execute("SELECT 1 FROM users WHERE username = %s", (account[0],)).fetchone()
        if not exists:
            create_user(*account)
    with database.connect() as db:
        db.execute(
            "UPDATE users SET plate = '59X1-000.00', vehicle_model = 'Honda Wave Alpha', vehicle_color = 'Đỏ' "
            "WHERE username = 'taixe' AND plate = ''"
        )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(response: Response, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    with database.connect() as db:
        db.execute("DELETE FROM sessions WHERE expires_at <= now()")
        db.execute(
            "INSERT INTO sessions VALUES (%s, %s, now() + make_interval(secs => %s))",
            (_token_hash(token), user_id, TTL_SECONDS),
        )
    response.set_cookie(COOKIE, token, max_age=TTL_SECONDS, httponly=True, samesite="lax", secure=COOKIE_SECURE)


def end_session(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        with database.connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = %s", (_token_hash(token),))
    response.delete_cookie(COOKIE)


def session_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    row = None
    if token:
        with database.connect() as db:
            row = db.execute(
                "SELECT u.id, u.username, u.full_name, u.role, u.vehicle FROM sessions s "
                "JOIN users u ON u.id = s.user_id WHERE s.token_hash = %s AND s.expires_at > now()",
                (_token_hash(token),),
            ).fetchone()
    if row is None:
        raise ProblemError(401, "Unauthorized", "Bạn cần đăng nhập để tiếp tục.")
    return row
