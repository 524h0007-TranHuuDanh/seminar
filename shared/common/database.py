"""Kết nối PostgreSQL. Mỗi service có database và tài khoản DB riêng (DATABASE_URL)."""

import os
import time
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row


@contextmanager
def connect():
    # Thoát khối `with` là commit; có lỗi thì rollback
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as connection:
        yield connection


def init(schema: str, attempts: int = 30) -> None:
    """Tạo bảng lúc khởi động, chờ nếu PostgreSQL chưa sẵn sàng."""
    for attempt in range(attempts):
        try:
            with connect() as db:
                db.execute(schema)
            return
        except psycopg.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(1)
