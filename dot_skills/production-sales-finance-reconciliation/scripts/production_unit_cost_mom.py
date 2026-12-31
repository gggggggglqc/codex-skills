"""Reconcile month-over-month finished production costs and all direct material usage."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pymysql

from reconciliation_db import connect


RESTORED = ("reduce_material_cost", "reduce_labor_cost", "reduce_workshop_cost", "reduce_outside_cost")
ROOT_FIELDS = ("finish_num", "total_cost", *RESTORED, "stock_cost_price")
PRODUCT_KEY = ("material_code", "factory_code", "warehouse_code")
CHILD_KEY = (*PRODUCT_KEY, "child_code", "send_warehouse_code")


def fetch(cursor, periods, filters):
    where = "r.calc_month IN (%s, %s) AND r.parent_id = 'root' AND r.stock_type = 3 AND r.product_type = 1"
    args = list(periods)
    for column, value in zip(("factory_code", "warehouse_code", "material_code"), filters):
        if value:
            where += f" AND r.{column} = %s"
            args.append(value)
    root_columns = ", ".join(f"r.{field}" for field in ROOT_FIELDS)
    cursor.execute(f"""
        SELECT r.calc_month, r.material_code, r.factory_code, r.warehouse_code,
               r.status, r.reduce_status, r.cost_detail_id, {root_columns}
        FROM erp_cost.produce_cost_detail r
        WHERE {where}
    """, args)
    roots = cursor.fetchall()
    cursor.execute(f"""
        SELECT r.calc_month, r.material_code, r.factory_code, r.warehouse_code,
               c.material_code AS child_code, c.send_warehouse_code, c.reduce_status,
               c.pick_num, c.pick_material_cost
        FROM erp_cost.produce_cost_detail r
        JOIN erp_cost.produce_cost_detail c
          ON c.parent_id = r.cost_detail_id AND c.root_id = r.root_id AND c.calc_month = r.calc_month
        WHERE {where} AND r.status = 20 AND r.finish_num > 0
          AND (c.pick_num <> 0 OR c.pick_material_cost <> 0 OR c.pick_num IS NULL)
    """, args)
    return roots, cursor.fetchall()


def sum_complete(values):
    total = Decimal(0)
    for value in values:
        if value is None:
            return None
        total += value
    return total


def per_unit(amount, qty):
    return amount / qty if amount is not None and qty is not None and qty > 0 else None


def finished_metrics(rows):
    qty = sum_complete(row["finish_num"] for row in rows)
    total = sum_complete(row["total_cost"] for row in rows)
    restored = {
        field + "_unit": per_unit(sum_complete(row[field] if row["reduce_status"] == 10 else None for row in rows), qty)
        for field in RESTORED
    }
    restored_total = sum_complete(restored.values())
    production_unit = per_unit(total, qty)
    stock_unit = per_unit(sum_complete(
        row["stock_cost_price"] * row["finish_num"]
        if row["reduce_status"] == 10 and row["stock_cost_price"] is not None else None
        for row in rows
    ), qty)
    return {
        "finish_quantity": qty,
        "production_total_cost": total,
        "production_unit_cost": production_unit,
        **restored,
        "restored_unit_total": restored_total,
        "inventory_issue_unit_cost": stock_unit,
        "production_minus_restored_unit": (
            production_unit - restored_total if production_unit is not None and restored_total is not None else None
        ),
        "unrestored_roots": sum(row["reduce_status"] != 10 for row in rows),
    }


def usage_metrics(rows, finished_qty):
    qty = sum_complete(row["pick_num"] for row in rows)
    amount = sum_complete(row["pick_material_cost"] if row["reduce_status"] == 10 else None for row in rows)
    return {
        "pick_quantity": qty,
        "pick_cost": amount,
        "pick_unit_cost": per_unit(amount, qty),
        "pick_quantity_per_finished_unit": per_unit(qty, finished_qty),
        "pick_cost_per_finished_unit": per_unit(amount, finished_qty),
        "unrestored_child_nodes": sum(row["reduce_status"] != 10 for row in rows),
    }


def grouped(rows, dimensions):
    result = defaultdict(list)
    for row in rows:
        result[row["calc_month"], tuple(row[name] for name in dimensions)].append(row)
    return result


def compare_periods(dims, group, periods, metrics):
    previous, current = periods
    result = []
    for key in sorted({identity for _, identity in group}, key=str):
        old_rows, new_rows = group.get((previous, key)), group.get((current, key))
        old = metrics(previous, key, old_rows) if old_rows else None
        new = metrics(current, key, new_rows) if new_rows else None
        diff, rate = {}, {}
        if old is not None and new is not None:
            for field, value in new.items():
                prior = old[field]
                diff[field] = value - prior if value is not None and prior is not None else None
                rate[field] = diff[field] / prior if prior and diff[field] is not None else None
        result.append({
            **dict(zip(dims, key)),
            "status": "仅上月" if new is None else "仅本月" if old is None else "两期有数据",
            "previous": old, "current": new, "difference": diff, "mom_rate": rate,
        })
    return result


def calculate(periods, roots, children):
    counts = Counter()
    covered = []
    seen = set()
    for row in roots:
        key = row["calc_month"], row["cost_detail_id"]
        if key in seen:
            raise ValueError(f"成品根节点重复，需要核实来源唯一性 {key}")
        seen.add(key)
        month = row["calc_month"]
        counts[month, "root_rows"] += 1
        if row["status"] != 20 or row["finish_num"] is None or row["finish_num"] <= 0:
            counts[month, "excluded_roots"] += 1
        else:
            covered.append(row)
            counts[month, "unrestored_roots"] += row["reduce_status"] != 10
    product = grouped(covered, PRODUCT_KEY)
    finish = {key: sum_complete(row["finish_num"] for row in rows) for key, rows in product.items()}
    finished_items = compare_periods(
        ("material_code",), grouped(covered, ("material_code",)), periods, lambda month, key, rows: finished_metrics(rows)
    )
    finished_items.sort(key=lambda row: abs(row["difference"].get("production_unit_cost") or Decimal(0)), reverse=True)
    return {
        "previous_month": periods[0].strftime("%Y-%m"),
        "current_month": periods[1].strftime("%Y-%m"),
        "coverage": {
            month.strftime("%Y-%m"): {name: counts[month, name] for name in ("root_rows", "excluded_roots", "unrestored_roots")}
            for month in periods
        },
        "finished_products": finished_items,
        "finished_by_warehouse": compare_periods(PRODUCT_KEY, product, periods, lambda month, key, rows: finished_metrics(rows)),
        "direct_materials": compare_periods(
            CHILD_KEY, grouped(children, CHILD_KEY), periods,
            lambda month, key, rows: usage_metrics(rows, finish.get((month, key[:len(PRODUCT_KEY)]))),
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--factory")
    parser.add_argument("--warehouse")
    parser.add_argument("--material")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--json-only", action="store_true", help="跳过同名 Excel 工作簿")
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取今天")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    if args.out.suffix.lower() == ".xlsx":
        parser.error("--out 请指定 JSON 文件，工作簿自动另存")
    current = date.fromisoformat(args.month + "-01")
    previous = (current - timedelta(days=1)).replace(day=1)
    try:
        with connect() as conn, conn.cursor() as cursor:
            roots, children = fetch(cursor, (previous, current), (args.factory, args.warehouse, args.material))
    except pymysql.MySQLError as error:
        raise SystemExit(f"成本环比取数失败，MySQL 错误码 {error.args[0]}") from None
    result = calculate((previous, current), roots, children)
    result["filters"] = {"工厂": args.factory, "完工仓": args.warehouse, "成品": args.material}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, default=str, indent=2)
    if not args.json_only:
        from production_cost_report import render
        render(result, args.out.with_suffix(".xlsx"), stamp=args.stamp)


if __name__ == "__main__":
    main()
