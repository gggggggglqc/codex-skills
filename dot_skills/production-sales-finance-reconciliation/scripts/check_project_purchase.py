"""Compare Q21 project-team purchase receipts for one month, using the ERP read-only profile."""

import argparse
import json
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pymysql
from pymysql.cursors import DictCursor

sys.path.insert(0, str(Path.home() / ".skills/database-config/scripts"))
from load_db_profile import load_profile


def query(cursor, sql, args=()):
    cursor.execute(sql, args)
    return cursor.fetchall()


def collect(cursor, start, end, month):
    sync = query(cursor, """
        SELECT stock_order_type, stock_reason, in_out_type, status, owner_codes, exclude_owner_codes,
               stock_remark, exclude_stock_remark
        FROM fms_cost.psi_other_stock_group_config
        WHERE psi_group_type = 'FACTORY_MATERIAL_RESALE_IN_STOCK'
          AND business_source = 'stockOrder' AND business_model = 1
    """)
    if len(sync) != 1:
        raise ValueError("确认 711 的目标期同步配置后再核对")
    config = sync[0]
    statuses = {int(value) for value in (config["status"] or "").split(",") if value}
    include_owners = set((config["owner_codes"] or "").split(",")) - {""}
    exclude_owners = set((config["exclude_owner_codes"] or "").split(",")) - {""}
    iom_rows = query(cursor, """
        SELECT w.district, s.stock_order_code AS order_code, s.warehouse_code AS warehouse,
               s.owner_code, s.status, s.comments, d.goods_code, d.unit_code,
               d.actual_num + d.defective_actual_num AS qty,
               (d.actual_num + d.defective_actual_num) * d.cost_price AS cost,
               (d.actual_num + d.defective_actual_num) * d.company_cost_price AS company_cost
        FROM erp_iom.stock_order s
        JOIN erp_iom.stock_order_detail d ON d.stock_order_code = s.stock_order_code
        JOIN oms_product.warehouse w ON w.warehouse_code = s.warehouse_code
        WHERE s.billing_time >= %s AND s.billing_time < %s
          AND s.order_type = %s AND s.reason = %s AND s.in_out_type = %s
          AND (w.warehouse_name LIKE '%%生产委外仓%%' OR (
              EXISTS (SELECT 1 FROM oms_product.produce_factory_warehouse f
                      WHERE f.warehouse_code = s.warehouse_code)
              AND (w.warehouse_use_type = 5 OR (w.warehouse_use_type <> 5 AND EXISTS (
                  SELECT 1 FROM oms_business.owner o WHERE o.code = s.owner_code AND o.name = '耗材'
              )))
          ))
    """, (start, end, config["stock_order_type"], config["stock_reason"], config["in_out_type"]))
    iom = []
    for row in iom_rows:
        remark = (row["comments"] or "").replace(" ", "").replace("\t", "")[:2]
        if ((not statuses or row["status"] in statuses)
            and (not include_owners or row["owner_code"] in include_owners)
            and row["owner_code"] not in exclude_owners
            and (not config["stock_remark"] or config["stock_remark"] == remark)
            and (not config["exclude_stock_remark"] or config["exclude_stock_remark"] != remark)):
            iom.append(row)
    fms = query(cursor, """
        SELECT r.id AS log_id, r.district, r.business_code AS order_code,
               r.in_stock_warehouse_code AS warehouse, r.owner_code,
               r.stock_type, r.psi_in_warehouse_type, r.psi_out_warehouse_type,
               r.push_status_factory, d.code AS goods_code, d.unit_code,
               d.num AS qty, d.cost_price AS cost, d.company_cost_price AS company_cost,
               EXISTS (SELECT 1 FROM fms_remote.king_dee_voucher_record p
                       WHERE p.account_book = 5 AND p.business_type = 8
                         AND p.business_id = CAST(r.id AS CHAR)) AS single_link,
               EXISTS (SELECT 1 FROM fms_cost.psi_merge_voucher_relation m
                       WHERE m.account_set = 5 AND m.psi_business_scene = 5
                         AND m.business_id = r.id) AS merge_link
        FROM fms_cost.psi_factory_other_stock_record r
        LEFT JOIN fms_cost.psi_factory_other_stock_record_detail d ON d.stock_id = r.id
        WHERE r.business_date >= %s AND r.business_date < %s AND r.psi_group_type = 711
    """, (start, end))
    imc = query(cursor, """
        SELECT district, goods_code, COUNT(DISTINCT order_type) AS type_count,
               SUM(income_num) AS qty, SUM(income_amount) AS cost
        FROM erp_cost.district_inventory_cost_details
        WHERE calculation_month = %s AND accounting_organization = 2 AND in_out_type = 1
          AND (order_type = 16 OR (order_type = 55 AND order_reason = 6))
        GROUP BY district, goods_code
    """, (month,))
    strategies = query(cursor, """
        SELECT DISTINCT c.stock_type, c.psi_in_warehouse_type, c.psi_out_warehouse_type
        FROM fms_cost.psi_group_config c
        JOIN fms_cost.psi_group_config_detail d ON d.config_id = c.id
        WHERE c.account_book = 5 AND c.psi_business_category = 2 AND c.psi_group_type = 711
    """)
    return iom, fms, imc, strategies


def aggregate(rows, dimensions, metrics):
    by_key = defaultdict(lambda: [Decimal(0)] * len(metrics))
    for row in rows:
        key = tuple(row[field] for field in dimensions)
        for index, field in enumerate(metrics):
            value = row[field]
            if value is None:
                by_key[key][index] = None
            elif by_key[key][index] is not None:
                by_key[key][index] += value
    return by_key


def compare(iom, fms, imc, strategies):
    doc_key = ("district", "order_code", "warehouse", "owner_code", "goods_code", "unit_code")
    cost_key = ("district", "goods_code")
    metrics = ("qty", "cost", "company_cost")
    source = aggregate(iom, doc_key, metrics)
    log = aggregate(fms, doc_key, metrics)
    imc_source = aggregate(
        (row if row["type_count"] == 1 else {**row, "qty": None, "cost": None} for row in imc),
        cost_key,
        metrics[:2],
    )
    imc_log = aggregate(fms, cost_key, metrics[:2])

    def pair(left, right, dimensions):
        return [
            {**dict(zip(dimensions, key)), "source": left.get(key), "target": right.get(key)}
            for key in sorted(left.keys() | right.keys(), key=str)
        ]

    stock_key = ("stock_type", "psi_in_warehouse_type", "psi_out_warehouse_type")
    config_keys = {tuple(row[name] for name in stock_key) for row in strategies}
    voucher = {}
    for row in fms:
        voucher[row["log_id"]] = {
            **{name: row[name] for name in ("log_id", "order_code", *stock_key, "push_status_factory",
                                          "single_link", "merge_link")},
            "strategy_match": tuple(row[name] for name in stock_key) in config_keys,
        }
    return {
        "documents": pair(source, log, doc_key),
        "imc_materials": pair(imc_source, imc_log, cost_key),
        "vouchers": list(voucher.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    start = date.fromisoformat(args.month + "-01")
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    profile = load_profile("erp-mysql")
    try:
        with pymysql.connect(host=profile["DB_HOST"], port=int(profile["DB_PORT"]),
                             user=profile["DB_USER"], password=profile["DB_PASSWORD"],
                             charset="utf8mb4", cursorclass=DictCursor,
                             connect_timeout=5, read_timeout=120) as conn, conn.cursor() as cursor:
            cursor.execute("START TRANSACTION READ ONLY")
            result = compare(*collect(cursor, start, end, args.month))
    except pymysql.MySQLError as error:
        raise SystemExit(f"711 取数失败，MySQL 错误码 {error.args[0]}") from None
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"month": args.month, **result}, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
