"""Shared month bounds, parameter batches and local evidence output."""

import gzip
import json
from datetime import date


def month_bounds(month, offset=0):
    first = date.fromisoformat(f"{month}-01")
    index = (first.year * 12) + first.month - 1 + offset
    year, month_index = divmod(index, 12)
    end_year, end_month_index = divmod(index + 1, 12)
    return date(year, month_index + 1, 1).isoformat(), date(end_year, end_month_index + 1, 1).isoformat()


def validate_month(parser, month):
    try:
        return month_bounds(month)
    except ValueError:
        parser.error("--month 必须是 YYYY-MM 格式的有效月份")


def prepare_output(parser, directory):
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        parser.error("--out 必须是新目录或空目录")
    directory.mkdir(parents=True, exist_ok=True)


def fetch(cursor, sql, params=()):
    if not sql.lstrip().upper().startswith("SELECT "):
        raise ValueError("只允许 SELECT 查询")
    cursor.execute(sql, params)
    return list(cursor.fetchall())


def keyed(cursor, sql, keys, before=(), after=()):
    values = sorted({str(key) for key in keys if key is not None and key != ""})
    rows = []
    for start in range(0, len(values), 300):
        batch = values[start:start + 300]
        placeholders = ",".join(["%s"] * len(batch))
        rows.extend(fetch(cursor, sql.format(keys=placeholders), (*before, *batch, *after)))
    return rows


def distinct(rows, *fields):
    # Callers use physical source identities to remove overlap between extracts.
    return list({tuple(row[field] for field in fields): row for row in rows}.values())


def save_json(directory, name, rows):
    path = directory / f"{name}.json.gz"
    temporary = directory / f".{name}.json.gz.tmp"
    with gzip.open(temporary, "wt", encoding="utf-8") as stream:
        json.dump(rows, stream, ensure_ascii=False, default=str)
    temporary.replace(path)
    print(name, len(rows), flush=True)
