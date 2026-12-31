"""Read-only MySQL connection for standalone reconciliation commands."""

import os
from pathlib import Path

PROFILES = {"erp-mysql": "ERP_MYSQL", "wms-mysql": "WMS_MYSQL"}


def load_profile(profile="erp-mysql"):
    prefix = PROFILES[profile]
    directory = Path(os.environ.get("RECONCILIATION_PROFILE_DIR") or Path.home() / ".config" / "db-profiles").expanduser()
    file = directory / f"{profile}.env"
    values = {}
    if file.is_file():
        for line in file.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, item = line.split("=", 1)
                values[key.strip()] = item.strip().strip('"').strip("'")

    for key in ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME", "DB_CHARSET", "DB_READONLY"):
        if profile == "erp-mysql" and key in os.environ:
            values[key] = os.environ[key]
        override = os.environ.get(f"{prefix}_{key}")
        if override is not None:
            values[key] = override
    missing = [key for key in ("DB_HOST", "DB_USER", "DB_PASSWORD") if not values.get(key)]
    if missing:
        raise ValueError(f"{profile} 缺少只读连接参数 {', '.join(missing)}")
    values.setdefault("DB_PORT", "3306")
    values.setdefault("DB_NAME", "")
    values.setdefault("DB_CHARSET", "utf8mb4")
    values.setdefault("DB_READONLY", "1")
    if values["DB_READONLY"] != "1":
        raise ValueError(f"{profile} 必须使用只读配置 DB_READONLY=1")
    return values


def connect(profile="erp-mysql", *, read_timeout=120, database=None):
    import pymysql

    values = load_profile(profile)
    connection = pymysql.connect(
        host=values["DB_HOST"], port=int(values["DB_PORT"]), user=values["DB_USER"],
        password=values["DB_PASSWORD"], database=database or values["DB_NAME"] or None,
        charset=values["DB_CHARSET"] or "utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=8, read_timeout=read_timeout,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION time_zone = '+08:00'")
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    except Exception:
        connection.close()
        raise
    return connection
