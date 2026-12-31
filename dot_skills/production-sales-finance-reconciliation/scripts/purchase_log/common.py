from collections import defaultdict
import csv
from datetime import date, datetime
from decimal import Decimal
import gzip
import json
from pathlib import Path
import re
import zipfile

import deliverables
from reporting import NUMBER

ZERO = Decimal("0")
CENT = Decimal("0.01")
SIX = Decimal("0.000001")

COUNT_FIELDS = {
    "docs", "lines", "suppliers", "groups", "wms_docs", "wms_lines",
    "finance_rows", "iom_rows", "fms_rows", "unpriced_rows",
    "pricing_failure_rows", "finance_zero_rows", "fms_zero_rows",
    "out_of_month_rows", "identical_fms_signatures", "difference_groups",
    "qty_difference_groups", "fee_808_difference_groups",
    "fee_807_difference_groups", "cg03_difference_groups",
    "cg04_difference_groups", "cg05_difference_groups",
    "full_raw_srm_month_lines", "full_raw_iom_month_lines",
}

NUMERIC_FIELDS = COUNT_FIELDS | {
    "qty", "gross", "net_master_tax", "net_iom_cost", "net_fms",
    "srm_qty", "iom_qty", "fms_qty", "srm_price", "iom_price",
    "iom_cost_price", "srm_gross", "iom_gross", "fms_gross",
    "srm_net_master_tax", "iom_net_master_tax", "iom_net_cost",
    "gross_delta", "net_delta", "master_tax_to_fms_delta", "tax_rate",
    "wms_receive_qty", "wms_inbound_qty", "srm_actual_qty",
    "finance_qty", "iom_actual_qty", "iom_arrive_qty", "unpriced_qty",
    "iom_minus_finance_qty", "fms_minus_finance_qty",
    "finance_808", "finance_808_recomputed", "fms_808",
    "fms_minus_finance_808", "finance_807", "finance_807_recomputed",
    "fms_807", "fms_minus_finance_807", "finance_value",
    "counterpart", "iom_value", "fms_value", "difference",
    "iom_minus_finance", "fms_minus_finance", "fms_810", "fms_811",
    "company_807_diff", "company_808_diff", "bridge_qty",
    "wms_sku_count", "iom_sku_count", "fms_sku_count",
}


def dec(value):
    if value in (None, ""):
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def total(rows, field):
    return sum((dec(row.get(field)) for row in rows), ZERO)


def joined(rows, field, separator=" | "):
    values = sorted({str(row[field]) for row in rows if row.get(field) not in (None, "")})
    return separator.join(values)


def month_bounds(month):
    start = date.fromisoformat(f"{month}-01")
    end = date(start.year + (1 if start.month == 12 else 0),
               1 if start.month == 12 else start.month + 1, 1)
    return start.isoformat(), end.isoformat()


def in_month(value, month):
    return str(value or "")[:7] == month


def read_gz(directory, *names):
    directory = Path(directory)
    for name in names:
        filename = name if name.endswith(".gz") else f"{name}.json.gz"
        path = directory / filename
        if path.exists():
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                return json.load(handle)
    return None


def read_csv(path):
    path = Path(path)
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _columns(rows, columns):
    if columns:
        return list(columns)
    seen = []
    for row in rows:
        for key in row:
            if key not in seen:
                seen.append(key)
    return seen


def write_csv(directory, name, rows, columns=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    headers = _columns(rows, columns)
    path = directory / name
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "" if row.get(key) is None else row.get(key) for key in headers})
    return path


def write_json(directory, name, payload):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
                    encoding="utf-8")
    return path


def extract_timestamp(*directories):
    for directory in directories:
        if not directory:
            continue
        directory = Path(directory)
        for name in ("extracted_at.txt", "queried_at.txt"):
            path = directory / name
            if path.exists():
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    return value
    return None


def max_timestamp(rows, fields):
    best = None
    for row in rows:
        for field in fields:
            value = row.get(field)
            if not value:
                continue
            digits = "".join(ch for ch in str(value)[:10] if ch.isdigit())
            if len(digits) < 8:
                continue
            candidate = f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
            if best is None or candidate > best:
                best = candidate
    return best


def fixed_datetime(stamp):
    try:
        return datetime.strptime(str(stamp), "%Y%m%d")
    except ValueError:
        return datetime(2000, 1, 1)


def _normalize_xlsx(path, stamp):
    fixed = fixed_datetime(stamp)
    temp = Path(str(path) + ".tmp")
    with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename == "docProps/core.xml":
                stamp_text = fixed.strftime("%Y-%m-%dT%H:%M:%SZ").encode("utf-8")
                content = re.sub(
                    rb"(<dcterms:modified\b[^>]*>)[^<]*(</dcterms:modified>)",
                    lambda match: match.group(1) + stamp_text + match.group(2),
                    content,
                )
            entry = zipfile.ZipInfo(info.filename, date_time=fixed.timetuple()[:6])
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = info.external_attr
            target.writestr(entry, content)
    temp.replace(path)


def save_workbook(book, path, stamp):
    fixed = fixed_datetime(stamp)
    book.properties.created = fixed
    book.properties.modified = fixed
    book.properties.creator = "production-sales-finance-reconciliation"
    book.properties.lastModifiedBy = "production-sales-finance-reconciliation"
    deliverables.save(book, path)
    _normalize_xlsx(path, stamp)
    return path


def add_sheet(book, name, rows, columns, *, widths=None, status_col=None, title=None):
    headers = list(columns)
    data = []
    formats = {}
    status_index = None
    for index, column in enumerate(headers, 1):
        if column in NUMERIC_FIELDS:
            formats[index] = deliverables.INTEGER if column in COUNT_FIELDS else NUMBER
        if column == status_col:
            status_index = index
    for row in rows:
        values = []
        for column in headers:
            value = row.get(column, "")
            if column in NUMERIC_FIELDS and value not in (None, ""):
                number = dec(value)
                if column in COUNT_FIELDS and number == number.to_integral_value():
                    value = int(number)
                else:
                    value = number
            values.append("" if value is None else value)
        data.append(values)
    return deliverables.sheet(book, name, headers, data, title=title, widths=widths,
                              formats=formats, status_col=status_index)


def grouped(rows, key_function):
    buckets = defaultdict(list)
    for row in rows:
        buckets[key_function(row)].append(row)
    return buckets
