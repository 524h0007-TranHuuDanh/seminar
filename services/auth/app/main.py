"""auth-service: tài khoản và phiên đăng nhập.

Gateway gọi GET /verify trước mọi request cần đăng nhập, rồi chuyển danh tính cho service
phía sau qua header X-User-*.
"""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from app import security
from app.db import SCHEMA
from app.schemas import DriverChanges, DriverProfile, LoginRequest, NewDriver, RegisterRequest, User
from common import database
from common.errors import ProblemError
from common.web import create_app


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init(SCHEMA)
    if os.environ.get("SEED_DEMO_USER", "true").lower() == "true":
        security.seed_demo_users()
    yield


app = create_app("auth-service", lifespan=lifespan)


# `def` thường (không async): PBKDF2 tốn CPU, FastAPI chạy trong threadpool
@app.post("/api/auth/register", response_model=User, status_code=201)
def register(body: RegisterRequest, response: Response):
    driver = body.role == "driver"
    if driver and not (body.vehicle and body.phone.strip()):
        raise ProblemError(400, "Invalid request", "Tài xế cần chọn loại xe và nhập số điện thoại.")
    user = security.create_user(
        body.username,
        body.password,
        body.full_name.strip(),
        body.role,
        body.phone.strip() if driver else "",
        body.vehicle if driver else None,
    )
    security.start_session(response, user["id"])
    return user


@app.post("/api/auth/login", response_model=User)
def login(body: LoginRequest, response: Response):
    user = security.check_credentials(body.username, body.password)
    security.start_session(response, user["id"])
    return user


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request):
    response = Response(status_code=204)
    security.end_session(request, response)
    return response


@app.get("/api/auth/me", response_model=User)
def me(request: Request):
    return security.session_user(request)


@app.get("/verify", status_code=204)
def verify(request: Request):
    """Cho gateway (nginx auth_request): 204 là cho qua, 401 là chặn."""
    user = security.session_user(request)
    headers = {"X-User-Id": str(user["id"]), "X-User-Role": user["role"], "X-User-Vehicle": user["vehicle"] or ""}
    return Response(status_code=204, headers=headers)


# --------------------------------------------------------------------------- nội bộ (gateway không mở)


@app.get("/internal/users/{user_id}", response_model=DriverProfile)
def profile(user_id: int):
    """Cho order-service lấy tên, số điện thoại, biển số của tài xế."""
    return security.get_user(user_id)


@app.get("/internal/drivers", response_model=list[DriverProfile])
def list_drivers():
    return security.list_drivers()


@app.post("/internal/drivers", response_model=DriverProfile, status_code=201)
def create_driver(body: NewDriver):
    user = security.create_user(
        body.username, body.password, body.full_name.strip(), "driver", body.phone or "", body.vehicle
    )
    return security.update_driver(user["id"], body.model_dump())


@app.patch("/internal/drivers/{user_id}", response_model=DriverProfile)
def update_driver(user_id: int, body: DriverChanges):
    return security.update_driver(user_id, body.model_dump())
