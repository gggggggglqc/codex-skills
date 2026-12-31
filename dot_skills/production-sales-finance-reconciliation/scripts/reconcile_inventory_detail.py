"""Read-only IMC inventory cost detail (57 completion / 166 material issue) reconciliation.

Usage
-----
Database fetch (read-only erp-mysql profile via reconciliation_db):
    python scripts/reconcile_inventory_detail.py --fetch --month YYYY-MM --out <new-dir> [--stamp YYYYMMDD]

Offline analysis (no database):
    python scripts/reconcile_inventory_detail.py --analysis <path> --out <dir> [--month YYYY-MM] [--stamp YYYYMMDD]

``--analysis`` accepts:
  * a run directory or summary.json with diff_details.csv / zero_price_keys.json
    alongside it (rendered as-is);
  * a JSON file or directory containing aggregate extraction rows
    ``left57``, ``left166``, ``right57``, ``right166`` (comparison is re-run).
    Optional keys: ``month``/``账期``, ``districts``/``核算区域``, ``raw57``, ``raw166``,
    ``queried_at``/``取数时间``.

SQL follows references/inventory-balance.md ("单据明细与核算明细"): left is
erp_iom.finance_finish_job (57) / erp_iom.finance_take_material(_detail) (166)
joined to oms_product.warehouse for accounting_organization=2 districts; right is
erp_cost.district_inventory_cost_details order_type 57/166. Default sample owner
exclusion code is OW018. Only SELECT statements are issued. Outputs: extraction
JSON (fetch only), summary.json, diff_details.csv, zero_price_keys.json, a five-sheet
workbook (核对总览 / 57完工入库 / 166领料出库 / 未入核算物料 / 差异明细),
核对报告.md and 钉钉回复.txt. Results are reported independently and never mixed
with production-log or FMS/finance-balance figures.
"""
import argparse
import csv
import datetime as dt
import json
from collections import defaultdict
from contextlib import closing
from decimal import Decimal as D
from pathlib import Path

import deliverables
from reconciliation_db import connect
from reporting import Report, decimal, display, status
from trade_extract import month_bounds, prepare_output

SAMPLE_OWNER = "OW018"
SUBJECT = "存货核算明细核对"
REPLY_SUBJECT = "存货核算明细"
QTY_TOL = D("0.000001")
AMT_TOL = D("0.01")
QTY_FMT = "#,##0.000000"
AMT_FMT = deliverables.MONEY
LEGS = {
    "57": {"label": "57完工入库", "diff_label": "57 完工入库",
           "left_key": ["district", "warehouse_code", "material_code"],
           "right_key": ["district", "warehouse_code", "goods_code"]},
    "166": {"label": "166领料出库", "diff_label": "166 领料出库",
            "left_key": ["district", "material_code"],
            "right_key": ["district", "goods_code"]},
}
DIFF_FIELDS = ["专项", "区域", "仓库", "物料", "单据数量", "核算数量", "数量差",
               "单据金额", "核算金额", "金额差", "差异类别"]
CATEGORIES = ("一致", "数量差", "金额差", "单据有核算无", "核算有单据无")


def _query(cursor, sql, params=()):
    if not sql.lstrip().upper().startswith("SELECT "):
        raise ValueError("只允许 SELECT 查询")
    cursor.execute(sql, params)
    return list(cursor.fetchall())


def fetch_extract(cursor, month):
    start, end = month_bounds(month)
    districts = sorted({row["district"] for row in _query(
        cursor,
        "SELECT DISTINCT district FROM oms_product.warehouse "
        "WHERE accounting_organization=2 AND district IS NOT NULL") if row.get("district") is not None})
    if not districts:
        raise ValueError("未找到核算组织 2 的核算区域")
    placeholders = ",".join(["%s"] * len(districts))
    base = [*districts, start, end]
    left57 = _query(cursor, f"""
        SELECT w.district, a.warehouse_code, a.material_code,
               SUM(a.arrive_num) qty,
               SUM(a.arrive_num * COALESCE(a.cost_price, 0)) amt,
               SUM(CASE WHEN a.cost_price IS NULL OR a.cost_price=0 THEN a.arrive_num ELSE 0 END) zero_price_qty,
               COUNT(*) n
        FROM erp_iom.finance_finish_job a
        JOIN oms_product.warehouse w ON w.warehouse_code=a.warehouse_code
         AND w.accounting_organization=2 AND w.district IN ({placeholders})
        WHERE a.billing_time>=%s AND a.billing_time<%s
          AND (a.owner_code IS NULL OR a.owner_code<>%s)
        GROUP BY 1,2,3""", [*districts, start, end, SAMPLE_OWNER])
    left166 = _query(cursor, f"""
        SELECT w.district, d.material_code,
               SUM(d.base_unit_apply_num) qty,
               SUM(d.base_unit_apply_num * COALESCE(d.cost_price, 0)) amt,
               SUM(CASE WHEN d.cost_price IS NULL OR d.cost_price=0 THEN d.base_unit_apply_num ELSE 0 END) zero_price_qty,
               COUNT(*) n
        FROM erp_iom.finance_take_material h
        JOIN erp_iom.finance_take_material_detail d
          ON d.finance_take_material_id=h.finance_take_material_id
        JOIN oms_product.warehouse w ON w.warehouse_code=h.emit_warehouse_code
         AND w.accounting_organization=2 AND w.district IN ({placeholders})
        WHERE h.billing_time>=%s AND h.billing_time<%s
          AND (h.owner_code IS NULL OR h.owner_code<>%s)
        GROUP BY 1,2""", [*districts, start, end, SAMPLE_OWNER])
    right57 = _query(cursor, """
        SELECT district, warehouse_code, goods_code,
               SUM(income_num) qty, SUM(income_amount) amt, COUNT(*) n
        FROM erp_cost.district_inventory_cost_details
        WHERE accounting_organization=2 AND calculation_month=%s AND order_type=57
        GROUP BY 1,2,3""", [month])
    right166 = _query(cursor, """
        SELECT district, goods_code,
               SUM(delivery_num) qty, SUM(delivery_amount) amt, COUNT(*) n
        FROM erp_cost.district_inventory_cost_details
        WHERE accounting_organization=2 AND calculation_month=%s AND order_type=166
        GROUP BY 1,2""", [month])
    raw57 = _query(cursor, f"""
        SELECT COUNT(*) n, SUM(a.arrive_num) qty
        FROM erp_iom.finance_finish_job a
        JOIN oms_product.warehouse w ON w.warehouse_code=a.warehouse_code
         AND w.accounting_organization=2 AND w.district IN ({placeholders})
        WHERE a.billing_time>=%s AND a.billing_time<%s
          AND (a.owner_code IS NULL OR a.owner_code<>%s)""",
         [*districts, start, end, SAMPLE_OWNER])[0]
    raw166 = _query(cursor, f"""
        SELECT COUNT(*) n, SUM(d.base_unit_apply_num) qty
        FROM erp_iom.finance_take_material h
        JOIN erp_iom.finance_take_material_detail d
          ON d.finance_take_material_id=h.finance_take_material_id
        JOIN oms_product.warehouse w ON w.warehouse_code=h.emit_warehouse_code
         AND w.accounting_organization=2 AND w.district IN ({placeholders})
        WHERE h.billing_time>=%s AND h.billing_time<%s
          AND (h.owner_code IS NULL OR h.owner_code<>%s)""",
         [*districts, start, end, SAMPLE_OWNER])[0]
    return {
        "left57": left57, "left166": left166, "right57": right57, "right166": right166,
        "raw57": raw57, "raw166": raw166, "districts": districts,
        "queried_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _dec(value, default=None):
    if value in (None, ""):
        return default
    if isinstance(value, D):
        return value
    try:
        return D(str(value))
    except Exception:
        return default


def _key_component(value):
    return "" if value is None else str(value)


def keyed(rows, key_columns, qty_col="qty", amt_col="amt"):
    result = {}
    for row in rows or []:
        key = tuple(_key_component(row.get(column)) for column in key_columns)
        quantity = _dec(row.get(qty_col), D(0))
        amount = _dec(row.get(amt_col), D(0))
        result[key] = (quantity, amount)
    return result


def compare(left_rows, right_rows, leg):
    spec = LEGS[leg]
    left_map = keyed(left_rows, spec["left_key"])
    right_map = keyed(right_rows, spec["right_key"])
    diffs = []
    cats = defaultdict(int)
    for key in sorted(set(left_map) | set(right_map)):
        left_qty, left_amt = left_map.get(key, (D(0), D(0)))
        right_qty, right_amt = right_map.get(key, (D(0), D(0)))
        qty_delta, amt_delta = left_qty - right_qty, left_amt - right_amt
        if key not in left_map:
            category = "核算有单据无"
        elif key not in right_map:
            category = "单据有核算无"
        elif abs(qty_delta) > QTY_TOL:
            category = "数量差"
        elif abs(amt_delta) >= AMT_TOL:
            category = "金额差"
        else:
            category = "一致"
        cats[category] += 1
        if category != "一致":
            diffs.append({
                "专项": spec["diff_label"], "区域": key[0],
                "仓库": key[1] if leg == "57" else "",
                "物料": key[-1],
                "单据数量": left_qty, "核算数量": right_qty, "数量差": qty_delta,
                "单据金额": left_amt, "核算金额": right_amt, "金额差": amt_delta,
                "差异类别": category,
            })
    return left_map, right_map, diffs, dict(cats)


def _stat(left_map, right_map, cats):
    def total(mapping, index):
        return sum((value[index] for value in mapping.values()), D(0))
    return {
        "单据键数": len(left_map), "核算键数": len(right_map),
        "单据物料数": len({key[-1] for key in left_map}), "核算物料数": len({key[-1] for key in right_map}),
        "单据数量合计": str(total(left_map, 0)), "核算数量合计": str(total(right_map, 0)),
        "数量差合计": str(total(left_map, 0) - total(right_map, 0)),
        "单据金额合计": str(total(left_map, 1)), "核算金额合计": str(total(right_map, 1)),
        "金额差合计": str(total(left_map, 1) - total(right_map, 1)),
        "分类": {name: cats.get(name, 0) for name in CATEGORIES},
    }


def _raw_stats(extract, leg):
    raw = extract.get(f"raw{leg}")
    if isinstance(raw, dict) and raw:
        return {str(key): str(value) for key, value in raw.items() if value is not None}
    rows = extract.get(f"left{leg}") or []
    if rows:
        count = sum(int(_dec(row.get("n"), D(0))) for row in rows)
        qty = sum((_dec(row.get("qty"), D(0)) for row in rows), D(0))
        return {"n": str(count), "qty": str(qty)}
    return {}


def _districts(extract, month):
    explicit = extract.get("districts") or extract.get("核算区域")
    if explicit:
        return list(explicit)
    values = set()
    for name in ("left57", "left166", "right57", "right166"):
        for row in extract.get(name) or []:
            if row.get("district") is not None:
                values.add(_key_component(row.get("district")))
    ordered = sorted(values, key=lambda x: (len(x), x))
    result = []
    for value in ordered:
        try:
            result.append(int(value))
        except ValueError:
            result.append(value)
    return result if result else None


def analyze(extract, month):
    left57 = extract.get("left57") or []
    left166 = extract.get("left166") or []
    right57 = extract.get("right57") or []
    right166 = extract.get("right166") or []
    l57, r57, d57, c57 = compare(left57, right57, "57")
    l166, r166, d166, c166 = compare(left166, right166, "166")
    districts = _districts(extract, month)
    if districts is None:
        districts = []
    start, end = month_bounds(month)
    queried_at = extract.get("queried_at") or extract.get("取数时间") or ""
    summary = {
        "账期": month, "自然月区间": [start, end],
        "核算区域": districts,
        "左57源行": _raw_stats(extract, "57"),
        "左166源行": _raw_stats(extract, "166"),
        "57完工入库": _stat(l57, r57, c57),
        "166领料出库": _stat(l166, r166, c166),
        "取数时间": queried_at,
    }
    zero_price = []
    for spec in (LEGS["57"], LEGS["166"]):
        rows = left57 if spec["label"] == "57完工入库" else left166
        for row in rows:
            if _dec(row.get("zero_price_qty"), D(0)) != 0:
                zero_price.append({"专项": spec["diff_label"],
                                   **{key: str(value) for key, value in row.items()}})
    return summary, d57 + d166, zero_price


def _norm_leg(value):
    return "".join(str(value or "").split())


def _leg_diffs(diffs, leg):
    target = _norm_leg(leg)
    return [row for row in diffs
            if _norm_leg(row.get("专项")) == target or _norm_leg(row.get("专项")).startswith(target)]


def _summary_value(row, key):
    value = row.get(key)
    if value in (None, ""):
        return None
    return _dec(value)


def _zero_price_for(zero_price, leg):
    target = _norm_leg(leg)
    return [row for row in zero_price
            if _norm_leg(row.get("专项")) == target or _norm_leg(row.get("专项")).startswith(target)]


def _zero_price_summary(zero_price, leg):
    rows = _zero_price_for(zero_price, leg)
    if not rows:
        return None
    quantity = sum((_dec(row.get("zero_price_qty"), D(0)) for row in rows), D(0))
    return len(rows), quantity


def _leg_summary_lines(summary, leg):
    spec = LEGS["57" if leg == "57完工入库" else "166"]
    data = summary.get(leg) or {}
    cats = data.get("分类") or {}
    lines = [
        f"一致键 {cats.get('一致', 0)}；数量差 {cats.get('数量差', 0)}；金额差 {cats.get('金额差', 0)}；"
        f"单据有核算无 {cats.get('单据有核算无', 0)}；核算有单据无 {cats.get('核算有单据无', 0)}。",
        f"数量合计：单据 {_fmt(_summary_value(data, '单据数量合计'))} / 核算 {_fmt(_summary_value(data, '核算数量合计'))} / "
        f"差 {_fmt(_summary_value(data, '数量差合计'))}。",
        f"金额合计：单据 {_fmt(_summary_value(data, '单据金额合计'))} / 核算 {_fmt(_summary_value(data, '核算金额合计'))} / "
        f"差 {_fmt(_summary_value(data, '金额差合计'))}。",
    ]
    return lines


def _fmt(value):
    if isinstance(value, D):
        return display(value)
    if value in (None, ""):
        return "—"
    if isinstance(value, str):
        number = _dec(value)
        return display(number) if number is not None and _looks_numeric(value) else value
    return str(value)


def _looks_numeric(text):
    try:
        D(text)
        return True
    except Exception:
        return False


def _leg_notes(leg, summary, diffs, zero_price):
    data = summary.get(leg) or {}
    cats = data.get("分类") or {}
    rows = _leg_diffs(diffs, leg)
    zero = _zero_price_summary(zero_price, "57完工入库" if leg.startswith("57") else "166领料出库")
    base = (f"一致键 {cats.get('一致', 0)}；数量差键 {cats.get('数量差', 0)}、金额差键 {cats.get('金额差', 0)}，"
            f"单据有核算无 {cats.get('单据有核算无', 0)}，核算有单据无 {cats.get('核算有单据无', 0)}")
    if rows:
        base += f"；差异键 {len(rows)} 个、物料 {len({r.get('物料') for r in rows})} 个"
    if zero:
        base += f"；零价键 {zero[0]} 个、零价数量 {display(zero[1])}"
    return base


def _key_bad_counts(leg, data, rows):
    cats = data.get("分类") or {}
    qty_total = _summary_value(data, "数量差合计")
    amt_total = _summary_value(data, "金额差合计")
    if rows:
        qty_bad = sum(1 for row in rows if abs(_dec(row.get("数量差"), D(0))) > QTY_TOL)
        amt_bad = sum(1 for row in rows if abs(_dec(row.get("金额差"), D(0))) >= AMT_TOL)
    else:
        one_sided = int(cats.get("单据有核算无") or 0) + int(cats.get("核算有单据无") or 0)
        qty_bad = int(cats.get("数量差") or 0) + (one_sided if qty_total not in (None, D(0)) else 0)
        amt_bad = int(cats.get("金额差") or 0) + (one_sided if amt_total not in (None, D(0)) else 0)
    return qty_bad, amt_bad


def build_report(month, summary, diffs, zero_price):
    districts = summary.get("核算区域") or []
    period = summary.get("自然月区间") or list(month_bounds(month))
    report = Report(
        f"{month} 存货核算明细核对",
        f"核算月 {month}，自然月 {period[0]} 至 {period[1]}（不含）；核算区域 "
        f"{', '.join(map(str, districts)) or '—'}。左为 IMC 财务单据明细（57 完工 / 166 领料），"
        "右为参与存货成本核算明细。57 按区域＋仓库＋物料，166 按区域＋物料；数量按基本单位，"
        "发生额按分比较。本项独立汇报，不与生产日志或 FMS/财务余额混计。")
    for leg in ("57完工入库", "166领料出库"):
        data = summary.get(leg) or {}
        rows = _leg_diffs(diffs, leg)
        cats = data.get("分类") or {}
        total_keys = sum(int(cats.get(name) or 0) for name in CATEGORIES)
        left_qty = _summary_value(data, "单据数量合计")
        right_qty = _summary_value(data, "核算数量合计")
        qty_delta = _summary_value(data, "数量差合计")
        left_amt = _summary_value(data, "单据金额合计")
        right_amt = _summary_value(data, "核算金额合计")
        amt_delta = _summary_value(data, "金额差合计")
        qty_bad, amt_bad = _key_bad_counts(leg, data, rows)
        qty_state = status(total_keys, qty_bad)
        amt_state = status(total_keys, amt_bad)
        qty_note = _leg_notes(leg, summary, diffs, zero_price)
        if rows and qty_bad:
            peak = max(rows, key=lambda row: abs(_dec(row.get("数量差"), D(0))))
            qty_note += (f"；最大单键数量差 {_fmt(peak.get('数量差'))}，"
                         f"区域 {peak.get('区域')} 物料 {peak.get('物料')}（{peak.get('差异类别')}）")
        amt_note = _leg_notes(leg, summary, diffs, zero_price)
        if left_amt == 0 and right_amt == 0:
            amt_note += "；两侧发生额均为 0，成本未回写期间如实展示"
        elif rows and amt_bad:
            peak = max(rows, key=lambda row: abs(_dec(row.get("金额差"), D(0))))
            amt_note += (f"；最大单键金额差 {_fmt(peak.get('金额差'))}，"
                         f"区域 {peak.get('区域')} 物料 {peak.get('物料')}（{peak.get('差异类别')}）")
        elif amt_delta not in (None, D(0)):
            amt_note += f"；分位一致，尾差 {_fmt(amt_delta)}"
        report.add(f"{leg} · 数量", qty_state, "单据数量 / 核算数量", left_qty, right_qty,
                   qty_delta, qty_note, leg)
        report.add(f"{leg} · 金额", amt_state, "单据金额 / 核算金额", left_amt, right_amt,
                   amt_delta, amt_note, leg)
    return report


def _summary_table_lines(summary):
    lines = ["| 专项 | 差异键 | 单据键 | 核算键 | 一致 | 数量差 | 金额差 | 单据有核算无 | 核算有单据无 | 单据数量 | 核算数量 | 数量差合计 | 单据金额 | 核算金额 | 金额差合计 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for leg in ("57完工入库", "166领料出库"):
        data = summary.get(leg) or {}
        cats = data.get("分类") or {}
        values = [leg, cats.get("数量差", 0) + cats.get("金额差", 0) + cats.get("单据有核算无", 0) + cats.get("核算有单据无", 0),
                  data.get("单据键数", 0), data.get("核算键数", 0),
                  cats.get("一致", 0), cats.get("数量差", 0), cats.get("金额差", 0),
                  cats.get("单据有核算无", 0), cats.get("核算有单据无", 0),
                  _summary_value(data, "单据数量合计"), _summary_value(data, "核算数量合计"),
                  _summary_value(data, "数量差合计"), _summary_value(data, "单据金额合计"),
                  _summary_value(data, "核算金额合计"), _summary_value(data, "金额差合计")]
        lines.append("| " + " | ".join(display(value) for value in values) + " |")
    return lines


def _diff_focus_lines(diffs):
    lines = []
    for leg_key, label in (("57", "57完工入库"), ("166", "166领料出库")):
        rows = _leg_diffs(diffs, leg_key)
        if not rows:
            lines.append(f"- {label}：无差异键。")
            continue
        peak = sorted(rows, key=lambda row: (-abs(_dec(row.get("数量差"), D(0))),
                                             -abs(_dec(row.get("金额差"), D(0))), str(row.get("区域")),
                                             str(row.get("物料"))))[:5]
        lines.append(f"- {label}：差异键 {len(rows)} 个，按数量差绝对值列前 {len(peak)} 个：")
        for row in peak:
            warehouse = f" 仓库 {row.get('仓库')}" if row.get("仓库") not in (None, "") else ""
            lines.append(
                f"  - 区域 {row.get('区域')}{warehouse} 物料 {row.get('物料')}："
                f"单据数量 {_fmt(row.get('单据数量'))} / 核算数量 {_fmt(row.get('核算数量'))}，"
                f"数量差 {_fmt(row.get('数量差'))}；单据金额 {_fmt(row.get('单据金额'))} / "
                f"核算金额 {_fmt(row.get('核算金额'))}，金额差 {_fmt(row.get('金额差'))}（{row.get('差异类别')}）")
    return lines


def _unbooked_rows(diffs, zero_price):
    by_leg = {}
    for key, leg in (("57", "57完工入库"), ("166", "166领料出库")):
        by_leg[key] = {str(row.get("物料")): row for row in _leg_diffs(diffs, leg)
                       if row.get("差异类别") == "单据有核算无"}
    zero_mats = {key: {str(row.get("material_code")) for row in _zero_price_for(zero_price, LEGS[key]["diff_label"])}
                 for key in ("57", "166")}
    rows = []
    for material in sorted(set(by_leg["57"]) | set(by_leg["166"])):
        first, second = by_leg["57"].get(material), by_leg["166"].get(material)
        reasons = []
        if material in zero_mats["57"]:
            reasons.append("57 单据存在零价数量（成本价为空或 0）")
        if material in zero_mats["166"]:
            reasons.append("166 单据存在零价数量（成本价为空或 0）")
        if not reasons:
            reasons.append("参与核算明细无对应键，需查区域核算覆盖或成本回写")
        rows.append([
            material,
            _dec(first.get("单据数量"), D(0)) if first else D(0),
            _dec(first.get("单据金额"), D(0)) if first else D(0),
            _dec(second.get("单据数量"), D(0)) if second else D(0),
            _dec(second.get("单据金额"), D(0)) if second else D(0),
            "；".join(reasons) + "，未进入参与核算明细。",
        ])
    return rows


def _unbooked_lines(rows):
    if not rows:
        return ["- 本次无单据有、核算无的物料。"]
    lines = [f"- 单据有、核算无的物料共 {len(rows)} 个："]
    for row in rows[:10]:
        lines.append(f"  - {row[0]}：57 数量 {_fmt(row[1])} / 金额 {_fmt(row[2])}，"
                     f"166 数量 {_fmt(row[3])} / 金额 {_fmt(row[4])}；{row[5]}")
    if len(rows) > 10:
        lines.append(f"  - 其余 {len(rows) - 10} 个物料见工作簿「未入核算物料」。")
    return lines


def _detail_rows(rows, leg):
    if leg == "57":
        fields = ["区域", "仓库", "物料", "单据数量", "核算数量", "数量差",
                  "单据金额", "核算金额", "金额差", "差异类别"]
    else:
        fields = ["区域", "物料", "单据数量", "核算数量", "数量差",
                  "单据金额", "核算金额", "金额差", "差异类别"]
    numeric = {"单据数量", "核算数量", "数量差", "单据金额", "核算金额", "金额差"}
    result = []
    for row in rows:
        result.append([_dec(row.get(field), D(0)) if field in numeric else (row.get(field) or "")
                       for field in fields])
    return fields, result


def _build_workbook(report, month, summary, diffs, zero_price, workbook_path):
    book = deliverables.workbook()
    period = summary.get("自然月区间") or list(month_bounds(month))
    extra = [
        ("范围与口径", [
            f"账期：{month}（自然月 {period[0]} 至 {period[1]}，不含）；核算区域："
            f"{', '.join(map(str, summary.get('核算区域') or [])) or '—'}。",
            "左：IMC 财务单据明细（57 erp_iom.finance_finish_job / 166 erp_iom.finance_take_material）；"
            "右：erp_cost.district_inventory_cost_details（order_type 57 / 166）。",
            f"取数时间：{summary.get('取数时间') or '—'}；报告批次：{workbook_path.stem.rsplit('_', 1)[-1]}。",
        ]),
        ("57 / 166 汇总", [f"57 完工入库：{line}" for line in _leg_summary_lines(summary, "57完工入库")] +
         [f"166 领料出库：{line}" for line in _leg_summary_lines(summary, "166领料出库")]),
        ("未入核算物料", _unbooked_lines(_unbooked_rows(diffs, zero_price))),
        ("边界说明", [
            "本项只核 IMC 单据明细与参与存货核算明细，结果单独汇报，不与生产日志或 FMS/财务余额混计。",
        ]),
    ]
    deliverables.overview(book, report, extra=extra)

    rows57 = _leg_diffs(diffs, "57")
    fields, values = _detail_rows(rows57, "57")
    page = deliverables.sheet(book, "57完工入库", fields, values,
                              title=f"57 完工入库差异明细（{len(rows57)} 键）",
                              formats={4: QTY_FMT, 5: QTY_FMT, 6: QTY_FMT, 7: AMT_FMT, 8: AMT_FMT, 9: AMT_FMT})
    lines = _leg_summary_lines(summary, "57完工入库")
    if not rows57:
        lines = ["本次无 57 完工入库差异键。"] + lines
    deliverables.text_lines(page, page.max_row + 2, lines, span=len(fields))

    rows166 = _leg_diffs(diffs, "166")
    fields166, values166 = _detail_rows(rows166, "166")
    page = deliverables.sheet(book, "166领料出库", fields166, values166,
                              title=f"166 领料出库差异明细（{len(rows166)} 键）",
                              formats={3: QTY_FMT, 4: QTY_FMT, 5: QTY_FMT, 6: AMT_FMT, 7: AMT_FMT, 8: AMT_FMT})
    lines = _leg_summary_lines(summary, "166领料出库")
    if not rows166:
        lines = ["本次无 166 领料出库差异键。"] + lines
    deliverables.text_lines(page, page.max_row + 2, lines, span=len(fields166))

    unbooked = _unbooked_rows(diffs, zero_price)
    headers = ["物料", "57单据数量", "57单据金额", "166单据数量", "166单据金额", "说明"]
    page = deliverables.sheet(book, "未入核算物料", headers, unbooked,
                              title=f"单据有、核算无的物料（{len(unbooked)} 个）",
                              formats={2: QTY_FMT, 3: AMT_FMT, 4: QTY_FMT, 5: AMT_FMT})
    if not unbooked:
        deliverables.text_lines(page, page.max_row + 2, ["本次无单据有、核算无的物料。"], span=len(headers))

    fields_all = DIFF_FIELDS
    numeric = {"单据数量", "核算数量", "数量差", "单据金额", "核算金额", "金额差"}
    all_rows = [[_dec(row.get(field), D(0)) if field in numeric else (row.get(field) or "")
                 for field in fields_all] for row in diffs]
    page = deliverables.sheet(book, "差异明细", fields_all, all_rows,
                              title=f"全部差异键（{len(diffs)} 个）",
                              formats={5: QTY_FMT, 6: QTY_FMT, 7: QTY_FMT,
                                       8: AMT_FMT, 9: AMT_FMT, 10: AMT_FMT})
    if not all_rows:
        deliverables.text_lines(page, page.max_row + 2, ["本次无差异键。"], span=len(fields_all))
    return book


def _narrative(month, summary, diffs, zero_price, workbook_name):
    period = summary.get("自然月区间") or list(month_bounds(month))
    unbooked = _unbooked_rows(diffs, zero_price)
    sections = [
        ("57 / 166 汇总", _summary_table_lines(summary)),
        ("差异定位", _diff_focus_lines(diffs)),
        ("未入核算物料", _unbooked_lines(unbooked)),
        ("口径与边界", [
            f"- 账期 {month}，自然月 {period[0]} 至 {period[1]}（不含）；核算组织 2，核算区域 "
            f"{', '.join(map(str, summary.get('核算区域') or [])) or '—'}。",
            f"- 左：57 取 erp_iom.finance_finish_job（数量 arrive_num，金额 arrive_num×cost_price，账务时间 billing_time）；"
            f"166 取 erp_iom.finance_take_material 及子表（数量 base_unit_apply_num，金额 base_unit_apply_num×cost_price，"
            f"账务时间表头 billing_time）；仓库限核算组织 2 核算区域仓库，排除样品货主（默认 {SAMPLE_OWNER}）。",
            "- 右：erp_cost.district_inventory_cost_details，accounting_organization=2、calculation_month=账期，"
            "order_type=57 取 income_num/income_amount，order_type=166 取 delivery_num/delivery_amount。",
            "- 键：57 区域＋仓库＋物料，166 区域＋物料；数量取基本单位，数量容差 0.000001，"
            "发生额按分比较（差额小于 0.01 记一致并保留尾差展示）。",
            "- 57 完工成本未回写期间两侧发生额同为 0，如实展示并注明。",
            "- 本项只核 IMC 单据明细与参与存货核算明细，结果单独汇报，不与生产日志或 FMS/财务余额混计。",
        ]),
        ("配套文件", [
            "- summary.json、diff_details.csv、zero_price_keys.json",
            f"- {workbook_name}（工作簿）",
            "- 核对报告.md、钉钉回复.txt",
        ]),
    ]
    return sections


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=DIFF_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in DIFF_FIELDS})


def render(out_dir, month, summary, diffs, zero_price, stamp=None, source_name="summary.json"):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, default=str, indent=2) + "\n", encoding="utf-8")
    _write_csv(out_dir / "diff_details.csv", diffs)
    (out_dir / "zero_price_keys.json").write_text(
        json.dumps(zero_price, ensure_ascii=False, default=str, indent=2) + "\n", encoding="utf-8")
    report = build_report(month, summary, diffs, zero_price)
    stamp_source = summary.get("取数时间") or summary.get("queried_at")
    resolved = deliverables.date_stamp(stamp_source, stamp)
    workbook_name = deliverables.standard_xlsx(month, SUBJECT, resolved)
    workbook_path = out_dir / workbook_name
    book = _build_workbook(report, month, summary, diffs, zero_price, workbook_path)
    deliverables.save(book, workbook_path)

    period = summary.get("自然月区间") or list(month_bounds(month))
    meta = [
        ("账期", f"{deliverables.month_label(month)}（{period[0]} 至 {period[1]}，不含）"),
        ("核算区域", ", ".join(map(str, summary.get("核算区域") or [])) or "—"),
        ("取数时间", stamp_source or "—"),
        ("报告日期", f"{resolved[:4]}-{resolved[4:6]}-{resolved[6:]}"),
        ("结果边界", "IMC 单据明细 ↔ 参与存货核算明细；单独汇报，不与生产日志或 FMS/财务余额混计"),
    ]
    sections = _narrative(month, summary, diffs, zero_price, workbook_name)
    notes = [
        "数量按基本单位，发生额按分比较；差额按左侧（单据明细）减右侧（参与核算明细）计算。",
        "本报告由技能内置脚本按核对结果自动生成。",
        "全程只读，未修改业务数据。",
    ]
    d57, d166 = _leg_diffs(diffs, "57"), _leg_diffs(diffs, "166")
    unbooked = len({str(row.get("物料")) for row in diffs if row.get("差异类别") == "单据有核算无"})
    reply_extra = f"57 差异键 {len(d57)} 个，166 差异键 {len(d166)} 个，未入核算物料 {unbooked} 个。"
    deliverables.write_deliverables(
        out_dir, month, REPLY_SUBJECT, report, stamp=resolved, queried_at=None, tab="核对总览",
        meta=meta, sections=sections, notes=notes, reply_extra=reply_extra)
    return {
        "workbook": workbook_path,
        "narrative": out_dir / "核对报告.md",
        "reply": out_dir / "钉钉回复.txt",
        "summary": out_dir / "summary.json",
        "diffs": out_dir / "diff_details.csv",
        "zero_price": out_dir / "zero_price_keys.json",
        "stamp": resolved,
        "sheets": [sheet.title for sheet in book.worksheets],
    }


def _load_existing_result(path):
    summary_path = path if path.is_file() else path / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    month = summary.get("账期")
    base = summary_path.parent
    diffs = []
    diff_path = base / "diff_details.csv"
    if diff_path.is_file():
        with diff_path.open(newline="", encoding="utf-8-sig") as stream:
            diffs = list(csv.DictReader(stream))
    zero_price = []
    zero_path = base / "zero_price_keys.json"
    if zero_path.is_file():
        zero_price = json.loads(zero_path.read_text(encoding="utf-8"))
    return summary, diffs, zero_price, base, month


def _load_extract(path):
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return data, data.get("month") or data.get("账期")
    extract = {}
    for name in ("left57", "left166", "right57", "right166", "raw57", "raw166"):
        candidate = path / f"{name}.json"
        if candidate.is_file():
            extract[name] = json.loads(candidate.read_text(encoding="utf-8"))
    meta_path = path / "extract_meta.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for key, value in meta.items():
            extract.setdefault(key, value)
    if not extract:
        raise FileNotFoundError(f"未找到可分析的提取文件：{path}")
    return extract, extract.get("month") or extract.get("账期")


def _looks_like_summary(data):
    return "账期" in data and "57完工入库" in data and "166领料出库" in data


def _looks_like_extract(data):
    return any(key in data for key in ("left57", "left166", "right57", "right166"))


def _save_extract(out_dir, extract, month):
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("left57", "left166", "right57", "right166"):
        (out_dir / f"{name}.json").write_text(
            json.dumps(extract.get(name) or [], ensure_ascii=False, default=str, indent=2) + "\n",
            encoding="utf-8")
    meta = {"month": month, "districts": extract.get("districts") or extract.get("核算区域") or [],
            "queried_at": extract.get("queried_at") or "",
            "raw57": extract.get("raw57") or {}, "raw166": extract.get("raw166") or {}}
    (out_dir / "extract_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, default=str, indent=2) + "\n", encoding="utf-8")


def _validate_month(parser, month):
    try:
        month_bounds(month)
    except Exception:
        parser.error("--month 必须是 YYYY-MM 格式的有效月份")
    return month


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fetch", action="store_true", help="从只读 ERP 提取并核对")
    parser.add_argument("--month", help="核算月 YYYY-MM（--fetch 必填；离线可推断）")
    parser.add_argument("--analysis", type=Path, help="离线分析已有提取 JSON 或 summary.json/目录")
    parser.add_argument("--out", required=True, type=Path, help="输出目录")
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取数据时间戳")
    args = parser.parse_args(argv)
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    if args.fetch and args.analysis:
        parser.error("--fetch 不能与 --analysis 一起使用")
    if not args.fetch and not args.analysis:
        parser.error("需提供 --fetch 或 --analysis")

    if args.fetch:
        if not args.month:
            parser.error("--fetch 需同时提供 --month")
        month = _validate_month(parser, args.month)
        prepare_output(parser, args.out)
        with closing(connect()) as connection:
            with connection.cursor() as cursor:
                extract = fetch_extract(cursor, month)
        extract["month"] = month
        _save_extract(args.out, extract, month)
        summary, diffs, zero_price = analyze(extract, month)
        info = render(args.out, month, summary, diffs, zero_price, stamp=args.stamp)
        print(info["workbook"], info["stamp"])
        return 0

    path = args.analysis
    if not path.exists():
        parser.error("--analysis 路径不存在")
    if path.is_dir() and (path / "summary.json").is_file():
        summary, diffs, zero_price, _, inferred = _load_existing_result(path)
        month = args.month or inferred
        if not month:
            parser.error("无法从结果推断月份，请提供 --month")
        month = _validate_month(parser, month)
        info = render(args.out, month, summary, diffs, zero_price, stamp=args.stamp)
        print(info["workbook"], info["stamp"])
        return 0
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if _looks_like_summary(data):
            summary, diffs, zero_price, _, inferred = _load_existing_result(path)
            month = args.month or inferred
            if not month:
                parser.error("无法从结果推断月份，请提供 --month")
            month = _validate_month(parser, month)
            info = render(args.out, month, summary, diffs, zero_price, stamp=args.stamp)
            print(info["workbook"], info["stamp"])
            return 0
        if isinstance(data, dict) and isinstance(data.get("summary"), dict):
            summary = data["summary"]
            diffs = data.get("diffs") or data.get("diff_details") or []
            zero_price = data.get("zero_price_keys") or []
            month = args.month or summary.get("账期")
            if not month:
                parser.error("无法从结果推断月份，请提供 --month")
            month = _validate_month(parser, month)
            info = render(args.out, month, summary, diffs, zero_price, stamp=args.stamp)
            print(info["workbook"], info["stamp"])
            return 0
    extract, inferred = _load_extract(path)
    month = args.month or inferred
    if not month:
        parser.error("无法从提取文件推断月份，请提供 --month")
    month = _validate_month(parser, month)
    if args.out.exists() and not args.out.is_dir():
        parser.error("--out 必须是目录")
    _save_extract(args.out, {**extract, "month": month}, month)
    summary, diffs, zero_price = analyze(extract, month)
    info = render(args.out, month, summary, diffs, zero_price, stamp=args.stamp)
    print(info["workbook"], info["stamp"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
