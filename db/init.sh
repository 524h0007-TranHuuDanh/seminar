#!/bin/sh
# Chạy mỗi lần `up` (service db-init): mỗi service một database và một tài khoản riêng.
# Cái nào có rồi thì bỏ qua, nên thêm service mới không phải xoá dữ liệu cũ.
set -e
export PGHOST=postgres PGUSER=postgres PGPASSWORD="$POSTGRES_PASSWORD"
create() {
  exists=$(psql -tAc "SELECT 1 FROM pg_database WHERE datname = '$1'")
  if [ "$exists" = "1" ]; then return 0; fi
  psql -v ON_ERROR_STOP=1 -v name="$1" -v password="$2" <<SQL
CREATE USER :"name" WITH PASSWORD :'password';
CREATE DATABASE :"name" OWNER :"name";
REVOKE CONNECT ON DATABASE :"name" FROM PUBLIC;
SQL
}
create auth_db "$AUTH_DB_PASSWORD"
create order_db "$ORDER_DB_PASSWORD"
create promotion_db "$PROMOTION_DB_PASSWORD"
create tracking_db "$TRACKING_DB_PASSWORD"
create dispatch_db "$DISPATCH_DB_PASSWORD"
