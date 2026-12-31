"""Reconcile factory sales-log quantities for S01–S05."""
import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from csv import DictReader, DictWriter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from reconciliation_db import connect
from trade_extract import month_bounds, prepare_output, validate_month

D = Decimal
ZERO = D(0)
RULES = {"S01": "443", "S02": "444", "S03": "445", "S04": "446", "S05": "459"}


def queries(period, neighbors):
    return {
        "fms_sales": ("""
    SELECT s.id,s.record_id,s.psi_group_type AS grp,s.business_code AS doc,s.sub_business_code AS line,
           s.business_date AS event_date,s.factory_code AS factory,s.out_warehouse_code AS out_wh,
           s.in_warehouse_code AS in_wh,s.owner_code AS owner,s.goods_code AS material,
           s.psi_data_from_type,s.actual_num AS ship,s.refund_num AS refund,
           h.reason AS source_reason
    FROM fms_cost.psi_factory_sales s
    LEFT JOIN erp_iom.stock_order h ON s.psi_group_type=459 AND h.stock_order_code=s.business_code
    WHERE s.business_date >= %s AND s.business_date < %s AND s.psi_group_type IN (443,444,445,446,459)
    """, period),
        "fms_sales_summary": ("""
    SELECT r.psi_group_type AS grp,r.business_date AS event_date,r.factory_code AS factory,r.owner_code AS owner,
           d.out_warehouse_code AS out_wh,d.in_warehouse_code AS in_wh,d.goods_code AS material,d.unit_code AS unit,
           SUM(d.actual_num) AS ship,SUM(d.refund_num) AS refund,COUNT(*) AS rows_n
    FROM fms_cost.psi_factory_sales_record r
    JOIN fms_cost.psi_factory_sales_record_detail d ON d.record_id=r.id
    WHERE r.business_date >= %s AND r.business_date < %s AND r.psi_group_type IN (443,444,445,446,459)
    GROUP BY r.psi_group_type,r.business_date,r.factory_code,r.owner_code,d.out_warehouse_code,d.in_warehouse_code,
             d.goods_code,d.unit_code
    """, period),
        "fms_sales_damage_adjacent": ("""
    SELECT s.id,s.business_code AS doc,s.sub_business_code AS line,s.business_date AS event_date,
           s.in_warehouse_code AS in_wh,s.owner_code AS owner,s.goods_code AS material,s.refund_num AS qty,
           h.reason AS source_reason
    FROM fms_cost.psi_factory_sales s
    LEFT JOIN erp_iom.stock_order h ON h.stock_order_code=s.business_code
    WHERE s.business_date >= %s AND s.business_date < %s AND s.psi_group_type=459
    """, neighbors),
        **{
            key: (f"""
    SELECT h.delivery_order_id AS doc,d.detail_id AS line,h.{clock} AS event_date,h.delivery_time,h.receive_date,
           h.factory_code AS factory,h.warehouse_code AS out_wh,h.receive_warehouse_code AS in_wh,h.owner_code AS owner,
           d.material_code AS material,d.sku_code,d.base_unit_code AS unit,d.actual_delivery_num AS qty,h.order_status AS status
    FROM mes_order.delivery_order h JOIN mes_order.delivery_order_detail d ON d.delivery_order_id=h.delivery_order_id
    WHERE h.{clock} >= %s AND h.{clock} < %s
    """, period)
            for key, clock in [("mes_ship", "delivery_time"), ("mes_receive", "receive_date")]
        },
        "mes_reject": ("""
    SELECT h.reject_order_id AS doc,d.detail_id AS line,h.receive_time AS event_date,h.receive_factory_code AS factory,
           h.receive_warehouse_code AS in_wh,h.receive_owner_code AS owner,d.material_code AS material,d.sku_code,
           d.base_unit_code AS unit,d.actual_num AS qty,h.order_status AS status
    FROM mes_order.reject_order h JOIN mes_order.reject_order_detail d ON d.reject_order_id=h.reject_order_id
    WHERE h.receive_time >= %s AND h.receive_time < %s
    """, period),
        "iom_reject": ("""
    SELECT h.stock_order_id AS doc,d.detail_id AS line,h.reject_order_id AS mes_doc,d.reject_order_detail_id AS mes_line,
           h.arrive_time AS event_date,h.billing_time,h.finish_time,h.factory_code AS factory,h.warehouse_code AS in_wh,
           h.owner_code AS owner,d.material_code AS material,d.base_unit_code AS unit,
           d.arrive_num AS good_arrive,d.defective_arrive_num AS bad_arrive,d.actual_num AS good_actual,
           d.defective_actual_num AS bad_actual,h.order_status AS status
    FROM erp_iom.delivery_reject_stock_order h
    JOIN erp_iom.delivery_reject_stock_order_detail d ON d.stock_order_id=h.stock_order_id
    LEFT JOIN mes_order.reject_order m ON m.reject_order_id=h.reject_order_id
    WHERE (h.arrive_time >= %s AND h.arrive_time < %s) OR (m.receive_time >= %s AND m.receive_time < %s)
    """, period * 2),
        "mes_return": ("""
    SELECT h.return_order_id AS doc,d.detail_id AS line,h.inbound_time AS event_date,h.receive_factory_code AS factory,
           h.receive_warehouse_code AS in_wh,h.receive_owner_code AS owner,d.material_code AS material,d.sku_code,
           d.base_unit_code AS unit,d.actual_num AS qty,h.order_status AS status
    FROM mes_order.return_order h JOIN mes_order.return_order_detail d ON d.return_order_id=h.return_order_id
    WHERE h.inbound_time >= %s AND h.inbound_time < %s
    """, period),
        "iom_return": ("""
    SELECT h.inbound_order_id AS doc,d.inbound_order_detail_id AS line,h.return_order_id AS mes_doc,
           d.return_order_detail_id AS mes_line,h.arrive_time AS event_date,h.billing_time,h.finish_time,
           h.factory_code AS factory,h.warehouse_code AS in_wh,h.owner_code AS owner,
           d.material_code AS material,d.unit_code AS unit,d.arrive_num AS good_arrive,
           d.actual_num AS good_actual,d.actual_defective_num AS bad_actual,h.status
    FROM erp_iom.produce_sale_return_inbound_order h
    JOIN erp_iom.produce_sale_return_inbound_order_detail d ON d.inbound_order_id=h.inbound_order_id
    LEFT JOIN mes_order.return_order m ON m.return_order_id=h.return_order_id
    WHERE (h.arrive_time >= %s AND h.arrive_time < %s) OR (m.inbound_time >= %s AND m.inbound_time < %s)
    """, period * 2),
        "iom_damage": ("""
    SELECT h.stock_order_code AS doc,d.id AS line,h.arrived_time AS event_date,h.billing_time,
           h.external_order_id,h.warehouse_code AS in_wh,h.owner_code AS owner,d.goods_code AS material,
           d.unit_code AS unit,d.actual_num AS good_actual,d.defective_actual_num AS bad_actual,h.status,h.reason
    FROM erp_iom.stock_order h JOIN erp_iom.stock_order_detail d ON d.stock_order_code=h.stock_order_code
    WHERE h.in_out_type=1 AND h.order_type=1 AND h.reason IN (55,56)
      AND ((h.arrived_time >= %s AND h.arrived_time < %s) OR (h.billing_time >= %s AND h.billing_time < %s))
    """, neighbors * 2),
    }


def read(out, name):
    with (out / f"{name}.csv").open(newline="", encoding="utf-8-sig") as stream:
        return list(DictReader(stream))


def write(out, name, rows, fields=None):
    if fields is None:
        fields = tuple(dict.fromkeys(k for row in rows for k in row))
    with (out / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def num(row, column):
    return D(row.get(column) or "0").quantize(D("0.000001"), rounding=ROUND_HALF_UP)


def by_month(row, month, column="event_date"):
    return row[column][:7] == month


def event(row, qty, *fields, **metadata):
    missing = any(row.get(k) in (None,"") for k in fields)
    return {**row, **({"missing_qty": True} if missing else {}), "event_date": row["event_date"][:10], "qty": qty, **metadata}


def group(rows, fields):
    grouped = defaultdict(lambda: [ZERO, []])
    for row in rows:
        key = tuple(row[field] for field in fields)
        grouped[key][0] += row["qty"]
        grouped[key][1].append(row)
    return grouped


def compare(rule, check, left, right, fields, details):
    a, b = group(left, fields), group(right, fields)
    count = Counter()
    for key in sorted(a.keys() | b.keys()):
        ln, la = a.get(key, (ZERO, []))
        rn, rb = b.get(key, (ZERO, []))
        source_key_missing = any(not value for field, value in zip(fields, key) if field in ("doc", "line", "material"))
        state = (
            "数量缺失" if any(r.get("missing_qty") for r in la+rb) else
            "仅日志" if not rb else
            "仅对侧" if not la else
            "来源键缺失" if source_key_missing else
            "数量差" if ln != rn else "一致"
        )
        count[state] += 1
        duplicate = "line" in fields and (len(la)>1 or len(rb)>1)
        if state != "一致" or duplicate:
            details.append({
                "rule": rule, "check": check, "state": "明细重复待核" if state == "一致" else state, **dict(zip(fields, key)),
                "fms_qty": ln if la and not any(r.get("missing_qty") for r in la) else None,
                "business_qty": rn if rb and not any(r.get("missing_qty") for r in rb) else None,
                "fms_minus_business": ln - rn if state in ("数量差","一致") else None,
                "fms_lines": len(la), "business_lines": len(rb),
                "fms_ids": "|".join(str(x.get("log_line", x.get("id", x.get("line", "")))) for x in la),
                "business_ids": "|".join(str(x.get("line", "")) for x in rb),
            })
    total_a = sum((r["qty"] for r in left), ZERO)
    total_b = sum((r["qty"] for r in right), ZERO)
    duplicates_a = sum(len(v[1]) > 1 for v in a.values())
    duplicates_b = sum(len(v[1]) > 1 for v in b.values())
    if not count:
        status = "无可比记录"
    elif count["数量差"]:
        status = "有差异"
    elif count["数量缺失"] or count["来源键缺失"]:
        status = "缺数据"
    elif count["仅日志"] or count["仅对侧"]:
        status = "单边待核"
    elif "line" in fields and (duplicates_a or duplicates_b):
        status = "明细键重复待核"
    else:
        status = "通过"
    if not left or any(r.get("missing_qty") for r in left):
        total_a = None
    if not right or any(r.get("missing_qty") for r in right):
        total_b = None
    return {"rule": rule, "check": check, "fms_rows": len(left), "business_rows": len(right),
            "fms_docs": len({r.get("doc") for r in left}), "business_docs": len({r.get("doc") for r in right}),
            "fms_qty": total_a, "business_qty": total_b, "fms_minus_business": total_a - total_b if None not in (total_a,total_b) and status in ("通过","有差异") and not (count["仅日志"] or count["仅对侧"] or count["来源键缺失"]) else None,
            "matched_keys": count["一致"], "fms_only_keys": count["仅日志"], "business_only_keys": count["仅对侧"],
            "quantity_diff_keys": count["数量差"], "missing_qty_keys":count["数量缺失"], "missing_key_count": count["来源键缺失"], "fms_duplicate_keys": duplicates_a,
            "business_duplicate_keys": duplicates_b,
            "empty_key_components": [field for index, field in enumerate(fields) if any(not key[index] for key in a.keys() | b.keys())],
            "status": status}


def total(rows, column="qty"):
    return sum((num(r, column) for r in rows), ZERO)


def reconcile(out, month):
    sales = read(out, "fms_sales")
    sales_summary = read(out, "fms_sales_summary")
    diffs, summary, scopes = [], [], []
    sales_ui = ("event_date", "factory", "out_wh", "in_wh", "owner", "material")
    base_sales_key = ("doc", "line", "event_date", "factory", "owner", "material")
    source_id_key = ("doc", "line", "in_wh", "owner", "material")
    matching_units = []
    source_units = []
    context = {}

    def record_dimensions(rule, left, right, dim):
        a, b = group(left, (dim,)), group(right, (dim,))
        for key in sorted(a.keys() | b.keys()):
            ql, rows_l = a.get(key, (ZERO, []))
            qr, rows_r = b.get(key, (ZERO, []))
            scopes.append(dict(rule=rule, dimension=dim, code=key[0], fms_rows=len(rows_l), business_rows=len(rows_r),
                               fms_qty=ql, business_qty=qr, fms_minus_business=ql-qr))

    for rule, grp in RULES.items():
        qty_field = "ship" if rule in ("S01", "S02") else "refund"
        left_all = [event(r, num(r, qty_field), qty_field) for r in sales if r["grp"] == grp]
        ui = [event(r, num(r, qty_field), qty_field) for r in sales_summary if r["grp"] == grp]
        matching_units.extend(dict(rule=rule, unit=u, rows=n) for u, n in Counter(r["unit"] for r in ui).items())
        summary.append(compare(rule, "日志来源详情对页面子单汇总", left_all, ui, sales_ui, diffs))
        if rule in ("S01", "S02"):
            src_name = "mes_ship" if rule == "S01" else "mes_receive"
            src = read(out, src_name)
            right = [event(r, num(r, "qty"), "qty") for r in src if r["status"] == "30"]
            left = left_all
            key = (*base_sales_key, "out_wh", "in_wh")
            if rule == "S02":
                older = [r for r in right if r["delivery_time"] and r["delivery_time"][:10] < f"{month}-01"]
                context["S02_前月发货"] = {"rows": len(older), "docs": len({r["doc"] for r in older}), "qty": total(older)}
        elif rule in ("S03", "S04"):
            is_reject = rule == "S03"
            iom = read(out, "iom_reject" if is_reject else "iom_return")
            mes = read(out, "mes_reject" if is_reject else "mes_return")
            accepted = ("30", "40", "50", "60") if is_reject else ("15", "20", "25", "30")
            iom_month = [r for r in iom if by_month(r, month) and r["status"] in accepted]
            arrive_fields = ("good_arrive","bad_arrive") if is_reject else ("good_arrive",)
            arrived = [event(r, sum(num(r,k) for k in arrive_fields), *arrive_fields) for r in iom_month]
            right = [event(r, num(r, "good_actual") + num(r, "bad_actual"), "good_actual","bad_actual") for r in iom_month]
            key = (*base_sales_key, "in_wh")
            left = left_all
            summary.append(compare(rule, "FMS 对 IOM 到货量", left, arrived, key, diffs))
            mes_lines = [{**r, "doc": r["mes_doc"], "line": r["mes_line"]} for r in right]
            mes_right = [event(r, num(r, "qty"), "qty") for r in mes]
            summary.append(compare(rule, "IOM 实际正残合计对 MES 页面", mes_lines, mes_right, key, diffs))
            context[rule] = {"iom_actual_good": total(iom_month, "good_actual"),
                             "iom_actual_bad": total(iom_month, "bad_actual"),
                             "iom_arrive_good": total(iom_month, "good_arrive"),
                             "iom_arrive_bad": total(iom_month, "bad_arrive") if is_reject else None,
                             "MES状态": dict(Counter(r["status"] for r in mes)),
                             "IOM状态": dict(Counter(r["status"] for r in iom_month))}
        else:
            iom = read(out, "iom_damage")
            allowed = ("14", "3", "6", "13")
            def normalized_damage(row):
                return event(row, num(row, "good_actual") + num(row, "bad_actual"), "good_actual","bad_actual")
            left = [r for r in left_all if r["source_reason"] == "55"]
            right = [normalized_damage(r) for r in iom
                     if r["reason"] == "55" and r["status"] in allowed and by_month(r, month, "billing_time")]
            key = source_id_key
            arrived = [normalized_damage(r) for r in iom if r["reason"] == "55" and r["status"] in allowed and by_month(r, month)]
            summary.append(compare(rule, "理由55到货归期校验", left, arrived, (*key, "event_date"), diffs))
            exception_rows = [normalized_damage(r) for r in iom if r["reason"] == "56" and by_month(r, month, "billing_time")]
            adjacent_fms = [event(r, num(r, "qty"), "qty") for r in read(out, "fms_sales_damage_adjacent")
                            if r["source_reason"] == "55"]
            by_arrival = group(adjacent_fms, (*key, "event_date"))
            crossing_rows = []
            for row in iom:
                if (row["reason"] != "55" or row["status"] not in allowed
                        or by_month(row, month) == by_month(row, month, "billing_time")):
                    continue
                signature = (*[row[field] for field in key], row["event_date"][:10])
                fms_qty, candidates = by_arrival.get(signature, (ZERO, []))
                crossing_rows.append(dict(row, matching_fms_ids="|".join(r["id"] for r in candidates),
                                          matching_fms_qty=fms_qty if candidates else "",
                                          pair_status="同单同源行跨月" if len(candidates) == 1 and fms_qty == normalized_damage(row)["qty"]
                                          else "跨期待核"))

            write(out, "damage_56_excluded", exception_rows,
                  ("doc", "line", "event_date", "billing_time", "external_order_id", "in_wh", "owner",
                   "material", "unit", "good_actual", "bad_actual", "status", "reason", "qty", "missing_qty"))
            write(out, "damage_cross_period", crossing_rows,
                  ("doc", "line", "event_date", "billing_time", "external_order_id", "in_wh", "owner",
                   "material", "unit", "good_actual", "bad_actual", "status", "reason", "matching_fms_ids",
                   "matching_fms_qty", "pair_status"))
            unresolved = [r for r in left_all if r["source_reason"] not in ("55", "56")]
            if unresolved:
                summary.append(compare(rule, "日志采购货损原因回联待核", unresolved, [], key, diffs))
            context["S05"] = {"日志理由55明细": len(left), "日志理由56明细": sum(r["source_reason"] == "56" for r in left_all),
                             "日志未回联原因明细": sum(r["source_reason"] not in ("55","56") for r in left_all),
                             "跨月明细": len(crossing_rows),
                             "业务理由56排除明细": len(exception_rows), "业务理由56排除数量": total(exception_rows)}
        source_units.extend(dict(rule=rule, unit=unit, rows=n) for unit, n in Counter(r["unit"] for r in right).items())
        summary.append(compare(rule, "主核对", left, right, key, diffs))
        record_dimensions(rule, left, right, "in_wh" if rule == "S05" else "factory")

    from check_summaries import sales_report
    sales_report(month,summary,diffs,out)
    write(out, "results", summary)
    write(out, "factory_warehouse_rollup", scopes,
          ("rule", "dimension", "code", "fms_rows", "business_rows", "fms_qty", "business_qty", "fms_minus_business"))
    write(out, "sales_summary_unit_availability", matching_units, ("rule", "unit", "rows"))
    write(out, "sales_source_unit_availability", source_units, ("rule", "unit", "rows"))
    diff_fields = ("rule","check","state","grp","doc","line","event_date","factory","out_wh","in_wh",
                   "wh","owner","material","unit","fms_qty","business_qty","fms_minus_business","fms_lines",
                   "business_lines","fms_ids","business_ids")
    write(out, "differences", sorted(diffs, key=lambda r: (r["rule"], r["check"], r.get("doc",""), r.get("line",""))), diff_fields)
    (out / "results.json").write_text(json.dumps({"month": month, "checks": summary, "context": context},
                                                default=str, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def extract(out, period, neighbors):
    from pymysql.cursors import SSDictCursor

    with closing(connect()) as connection:
        for name, (sql, params) in queries(period, neighbors).items():
            if not sql.lstrip().upper().startswith("SELECT "):
                raise ValueError("只允许 SELECT 查询")
            temporary = out / f".{name}.csv.tmp"
            with connection.cursor(SSDictCursor) as cursor:
                cursor.execute(sql, params)
                fields = [column[0] for column in cursor.description]
                with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = DictWriter(stream, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(cursor)
            temporary.replace(out / f"{name}.csv")


def main():
    parser = argparse.ArgumentParser(description="按月提取并双向核对工厂销售日志 S01–S05 数量")
    parser.add_argument("--month", required=True, help="核对月份 YYYY-MM")
    parser.add_argument("--out", type=Path, required=True, help="取数与核对输出目录")
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取数据时间戳")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    period = validate_month(parser, args.month)
    neighbors = (month_bounds(args.month, -1)[0], month_bounds(args.month, 1)[1])
    prepare_output(parser, args.out)
    extract(args.out, period, neighbors)
    reconcile(args.out, args.month)
    from sales_log_output import render
    render(args.out, stamp=args.stamp)


if __name__ == "__main__":
    main()
