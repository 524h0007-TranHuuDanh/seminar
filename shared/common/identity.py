"""Người dùng hiện tại, theo header do gateway gắn sau khi auth-service xác nhận phiên.

Chỉ tin được vì các service không mở cổng ra ngoài: mọi request từ trình duyệt đều qua gateway,
và gateway luôn GHI ĐÈ các header này.
"""

from fastapi import Depends, Header

from common.errors import ProblemError


def current_user(
    x_user_id: str = Header(default=""),
    x_user_role: str = Header(default=""),
    x_user_vehicle: str = Header(default=""),
) -> dict:
    if not x_user_id.isdigit():
        raise ProblemError(401, "Unauthorized", "Bạn cần đăng nhập để tiếp tục.")
    return {"id": int(x_user_id), "role": x_user_role, "vehicle": x_user_vehicle or None}


def current_customer(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "customer":
        raise ProblemError(403, "Forbidden", "Chức năng này dành cho tài khoản khách hàng.")
    return user


def current_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise ProblemError(403, "Forbidden", "Chức năng này dành cho quản trị viên.")
    return user


def current_driver(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "driver":
        raise ProblemError(403, "Forbidden", "Chức năng này dành cho tài khoản tài xế.")
    return user
