"""Extract 804 fees and external outsourcing completion evidence."""
import argparse
from datetime import datetime, timedelta, timezone
from contextlib import closing
from pathlib import Path

from reconciliation_db import connect
from trade_extract import distinct, fetch, keyed, prepare_output, save_json, validate_month

SOURCES = {
    "finance": ("""
SELECT h.stock_order_id doc,h.order_billing_time date,h.entrusting_party_code party,
       h.commissioned_party_code supplier,h.outsourcing_order_id outsourcing_doc,
       h.factory_code factory,h.warehouse_code wh,h.in_stock_source source,h.calc_status,
       h.fail_reason,h.calc_success_time,h.create_time head_created,d.id row_id,
       d.detail_id finance_line,d.material_code material,d.product_type,d.actual_num qty,
       d.outsourcing_tax_freight_price unit_price_808,d.outsourcing_tax_freight_cost amount_808,
       d.outsourcing_not_tax_freight_price unit_price_807,d.outsourcing_not_tax_freight_cost amount_807,
       d.create_time detail_created,d.update_time detail_updated
FROM erp_cost.outsourcing_order h
LEFT JOIN erp_cost.outsourcing_order_detail d ON d.outsourcing_order_id=h.outsourcing_order_id
WHERE h.outsourcing_order_type=2 AND {scope}
""", "h.order_billing_time", "h.stock_order_id"),
    "iom": ("""
SELECT h.stock_order_id doc,h.billing_time date,h.supplier_code supplier,h.factory_code factory,
       h.warehouse_code wh,h.owner_code owner,h.in_stock_source source,h.order_status status,
       h.arrive_time,h.finish_time,d.detail_id iom_line,d.material_code material,d.product_type,
       d.base_unit_code unit,d.actual_num actual_good,d.defective_actual_num actual_defective,
       d.arrive_num arrive_good,d.defective_arrive_num arrive_defective
FROM erp_iom.finish_job_stock_order h
LEFT JOIN erp_iom.finish_job_stock_order_detail d ON d.stock_order_id=h.stock_order_id
WHERE h.in_stock_source=20 AND {scope}
""", "h.billing_time", "h.stock_order_id"),
    "fms": ("""
SELECT h.business_code doc,h.business_date date,h.purchase_company_code party,
       h.seller_purchase_company_code seller_party,h.supplier_code supplier,h.factory_code factory,
       h.warehouse_code wh,h.owner_code owner,h.record_id fms_doc,h.flow_code flow,
       h.create_time head_created,d.id fms_line,d.material_code material,d.unit_code unit,
       d.purchase_company_code line_party,d.num qty,
       d.outsourcing_not_tax_freight_price amount_807,d.outsourcing_tax_freight_price amount_808,
       d.company_outsourcing_not_tax_freight_price amount_810,d.company_outsourcing_tax_freight_price amount_811,
       d.create_time detail_created,d.update_time detail_updated
FROM fms_cost.psi_factory_product_business_record h
LEFT JOIN fms_cost.psi_factory_product_business_record_detail d ON d.record_id=h.record_id
WHERE h.psi_group_type=804 AND {scope}
""", "h.business_date", "h.business_code"),
}

BRIDGE = """
SELECT j.stock_order_id doc,j.main_stock_order_id main_doc,
       COALESCE(NULLIF(j.stock_order_id,''),j.main_stock_order_id) effective_doc,
       j.finance_finish_job_id finance_line,j.stock_order_detail_id iom_line,
       j.factory_code factory,j.supplier_code supplier,j.material_code material,j.product_type,
       j.produce_type,j.base_unit_code unit,j.arrive_num bridge_qty,j.billing_time date,
       j.create_time bridge_created,j.update_time bridge_updated
FROM erp_iom.finance_finish_job j WHERE {scope}
"""
IDENTITIES = {"finance": ("outsourcing_doc","row_id"), "iom": ("doc","iom_line"), "fms": ("fms_doc","fms_line")}


def extract(cursor, period, names):
    rows = {}
    for name in names:
        statement, clock, _ = SOURCES[name]
        rows[name] = fetch(cursor, statement.format(scope=f"{clock} >= %s AND {clock} < %s"), period)
    docs = {row["doc"] for cohort in rows.values() for row in cohort}
    # Resolve a quote through the finance completion ID even when the log uses the
    # main stock order as fallback, and keep the original physical row reference.
    bridge = distinct(
        keyed(cursor, BRIDGE.format(scope="j.stock_order_id IN ({keys})"), docs)
        + keyed(cursor, BRIDGE.format(scope="j.main_stock_order_id IN ({keys})"), docs)
        + keyed(cursor, BRIDGE.format(scope="j.finance_finish_job_id IN ({keys})"),
                (row["finance_line"] for row in rows["finance"])),
        "finance_line", "doc", "main_doc", "iom_line",
    )
    docs.update(row[column] for row in bridge for column in ("doc", "effective_doc", "main_doc"))
    for name in names:
        statement, _, doc_col = SOURCES[name]
        peers = keyed(cursor, statement.format(scope=f"{doc_col} IN ({{keys}})"), docs)
        rows[name] = distinct(rows[name] + peers, *IDENTITIES[name])
    # Quote peers may carry an additional financial completion ID for the same stock order.
    bridge += keyed(cursor, BRIDGE.format(scope="j.finance_finish_job_id IN ({keys})"),
                    (row["finance_line"] for row in rows["finance"]))
    rows["bridge"] = distinct(bridge, "finance_line", "doc", "main_doc", "iom_line")
    return rows


def main():
    parser = argparse.ArgumentParser(description="提取 804 和 ERP 财务外部委外加工及财务完工桥接")
    parser.add_argument("--month", required=True, help="核对月份 YYYY-MM")
    parser.add_argument("--out", type=Path, required=True, help="取数输出目录")
    parser.add_argument("--fee-only", action="store_true", help="仅提取加工费链路，跳过库存业务完工单")
    args = parser.parse_args()
    period = validate_month(parser, args.month)
    prepare_output(parser, args.out)
    names = ("finance", "fms") if args.fee_only else ("finance", "fms", "iom")
    with closing(connect()) as connection, connection.cursor() as cursor:
        rows = extract(cursor, period, names)
    for name, records in rows.items():
        save_json(args.out, f"outsourcing_{name}", records)
    (args.out / "extracted_at.txt").write_text(
        datetime.now(timezone(timedelta(hours=8))).isoformat(), encoding="utf-8"
    )
    from reporting import extraction_note
    extraction_note(args.out, "委外加工费" if args.fee_only else "委外采购", args.month,
                    "范围包括 "+"、".join(names)+"。同一来源可能回联其他月份。",
                    "按完工单号、财务明细和委托方核对数量及加工费。未税与含税分别比较。")


if __name__ == "__main__":
    main()
