"""Extract CG01/CG02 dated cohorts and linked counterparts."""
import argparse
from datetime import datetime, timedelta, timezone
from contextlib import ExitStack, closing
from pathlib import Path

from reconciliation_db import connect
from trade_extract import distinct, fetch, keyed, prepare_output, save_json, validate_month

SOURCES = {
601: """SELECT h.delivery_order_id source_doc,h.status,h.supplier_code,h.receive_warehouse_code warehouse_code,
    h.audit_time,h.store_order_code,h.receive_time,h.arrived_date,h.tax_freight_total,h.additional_freight,
    d.sub_delivery_order_id source_line,d.purchase_order_id,d.purchase_line_id,d.warehouse_code line_wh,
    d.goods_code,d.unit_code,d.receive_num,d.actual_receive_num,d.delivery_num,d.reject_num,d.price gross_price,d.no_tax_price
    FROM srm_ops.delivery_order h LEFT JOIN srm_ops.sub_delivery_order d ON h.delivery_order_id=d.delivery_order_id""",
602: """SELECT h.refund_id source_doc,h.refund_status status,h.supplier_code,h.warehouse_code,h.owner_code,
    h.audit_time,h.stock_order_code,h.delivery_time,h.receipt_time,h.refund_source,h.goods_type,
    d.sub_refund_id source_line,d.warehouse_code line_wh,d.supplier_code line_supplier,d.goods_code,
    d.unit_code,d.deliver_num,d.actual_receive_num,d.tax_price gross_price,d.refund_price no_tax_price
    FROM srm_ops.refund_order h LEFT JOIN srm_ops.sub_refund_order d ON h.refund_id=d.refund_id"""
}

IOM = """SELECT h.stock_order_code stock_doc,h.source_order_id source_doc,h.status,h.order_type,
    h.warehouse_code,h.owner_code,h.supplier_code,h.billing_time,h.arrived_time,h.audit_time,h.confirm_time,
    d.id stock_line,d.sub_source_id source_line,d.goods_code,d.unit_code,d.num,d.actual_num,d.defective_actual_num,
    d.arrive_num,d.arrive_defective_num,d.tax_freight_price gross_price,d.no_tax_price,d.cost_price,d.cost_source
    FROM erp_iom.stock_order h LEFT JOIN erp_iom.stock_order_detail d ON h.stock_order_code=d.stock_order_code"""

FMS = """SELECT h.id head_id,h.psi_group_type,h.business_no,h.stock_order_code stock_doc,h.source_order_id source_doc,
    h.business_date,h.warehouse_code,h.in_warehouse_code,h.out_warehouse_code,h.supplier_code,h.owner_code,
    h.stock_type,h.factory_code,h.update_time head_update,d.id fms_line,d.goods_code,d.unit_code,
    d.purchase_order_id,d.purchase_line_id,d.num,d.refund_num,d.amount,d.refund_amount,
    d.no_tax_amount,d.no_tax_amount_points,d.purchase_company_code,d.update_time line_update
    FROM fms_cost.psi_factory_purchase_record h LEFT JOIN fms_cost.psi_factory_purchase_record_detail d ON h.business_no=d.business_no"""

WMS = """SELECT h.inbound_order_id wms_doc,h.out_delivery_order_id source_doc,h.receipt_warehouse_code warehouse_code,
    h.supplier_code,h.financial_audit_time audit_time,h.receive_time,h.order_status status,
    h.inbound_type,d.inbound_order_detail_id wms_line,d.goods_code,d.unit_code,
    d.receive_num,d.inbound_num,d.genuine_inbound_num,d.remnants_inbound_num,d.reject_num
    FROM wms_stock.inbound_order h LEFT JOIN wms_stock.inbound_order_detail d ON h.inbound_order_id=d.inbound_order_id"""


def extract(cursor, wms_cursor, group, warehouses, period, out, wms_month):
    marks = ",".join(["%s"] * len(warehouses))
    source_wh, source_key, stock_type, fms_wh = (
        ("receive_warehouse_code", "delivery_order_id", 5, "in_warehouse_code") if group == 601
        else ("warehouse_code", "refund_id", 6, "out_warehouse_code")
    )
    sr = fetch(cursor, SOURCES[group] + f"""
        WHERE h.{source_wh} IN ({marks}) AND h.audit_time >= %s AND h.audit_time < %s
        """, (*warehouses, *period))
    stock = fetch(cursor, IOM + f"""
        WHERE h.order_type=%s AND h.warehouse_code IN ({marks})
          AND h.billing_time >= %s AND h.billing_time < %s
        """, (stock_type, *warehouses, *period))
    if group == 601:
        stock += fetch(cursor, IOM + f"""
            WHERE h.order_type=%s AND h.warehouse_code IN ({marks})
              AND h.arrived_time >= %s AND h.arrived_time < %s
            """, (stock_type, *warehouses, *period))
    fms_month = fetch(cursor, FMS + f"""
        WHERE h.psi_group_type=%s AND h.{fms_wh} IN ({marks})
          AND h.business_date >= %s AND h.business_date < %s
        """, (group, *warehouses, *period))
    stock += keyed(cursor, IOM + " WHERE h.order_type=%s AND h.stock_order_code IN ({keys})",
                   (row["stock_doc"] for row in fms_month), (stock_type,))
    sr += keyed(cursor, SOURCES[group] + f" WHERE h.{source_key} IN ({{keys}})",
                (row["source_doc"] for row in stock + fms_month + wms_month))
    sr = distinct(sr, "source_doc", "source_line")
    stock += keyed(cursor, IOM + " WHERE h.order_type=%s AND h.source_order_id IN ({keys})",
                   (row["source_doc"] for row in sr + wms_month), (stock_type,))
    stock = distinct(stock, "stock_doc", "stock_line")
    fms = distinct(fms_month + keyed(
        cursor, FMS + " WHERE h.psi_group_type=%s AND h.stock_order_code IN ({keys})",
        (row["stock_doc"] for row in stock), (group,)
    ), "head_id", "fms_line")
    wms = wms_month
    if group == 601 and wms_cursor is not None:
        wms = distinct(wms_month + keyed(
            wms_cursor, WMS + " WHERE h.inbound_type=1 AND h.out_delivery_order_id IN ({keys})",
            (row["source_doc"] for row in sr + stock + fms)
        ), "wms_doc", "wms_line")
        save_json(out, "601_wms", wms)
    if group == 601:
        plan = keyed(cursor, """SELECT delivery_plan_id,purchase_order_id,purchase_line_id,supplier_code,
            warehouse_code,goods_code,unit_code,spu_type FROM srm_ops.delivery_plan WHERE delivery_plan_id IN ({keys})""",
            (row["source_line"] for row in stock))
        save_json(out, "601_delivery_plan", plan)
    suppliers = keyed(cursor, """SELECT supplier_code,supplier_name,group_internal_supplier,enabled,supplier_type,
        tax_rate,update_time FROM srm_supply.supplier WHERE supplier_code IN ({keys})""",
        (row["supplier_code"] for row in sr + stock + fms + wms))
    for name, rows in (("srm", sr), ("iom", stock), ("fms", fms), ("suppliers", suppliers)):
        save_json(out, f"{group}_{name}", rows)


def main():
    parser = argparse.ArgumentParser(description="提取工厂采购日志 601/602、库存与审核明细及跨期对侧")
    parser.add_argument("--month", required=True, help="核对月份 YYYY-MM")
    parser.add_argument("--warehouse", action="append", required=True, help="当期适用仓库编码，每仓指定一次")
    parser.add_argument("--out", type=Path, required=True, help="取数输出目录")
    parser.add_argument("--skip-wms", action="store_true", help="仅执行 ERP 侧提取")
    args = parser.parse_args()
    period = validate_month(parser, args.month)
    warehouses = tuple(dict.fromkeys(code.strip() for code in args.warehouse))
    if "" in warehouses:
        parser.error("--warehouse 不能为空")
    prepare_output(parser, args.out)

    with ExitStack() as stack:
        erp = stack.enter_context(closing(connect()))
        cursor = stack.enter_context(erp.cursor())
        warehouses_rows = keyed(cursor, """SELECT w.warehouse_code,w.warehouse_name,w.warehouse_use_type,w.district,
            b.factory_code FROM oms_product.warehouse w
            LEFT JOIN oms_product.produce_factory_warehouse b ON b.warehouse_code=w.warehouse_code
            WHERE w.warehouse_code IN ({keys})""", warehouses)
        save_json(args.out, "warehouse_scope", warehouses_rows)
        wms_cursor = None
        wms_month = []
        if not args.skip_wms:
            wms = stack.enter_context(closing(connect("wms-mysql")))
            wms_cursor = stack.enter_context(wms.cursor())
            marks = ",".join(["%s"] * len(warehouses))
            wms_month = fetch(wms_cursor, WMS + f"""
                WHERE h.inbound_type=1 AND h.receipt_warehouse_code IN ({marks})
                  AND h.financial_audit_time >= %s AND h.financial_audit_time < %s
                """, (*warehouses, *period))
        extract(cursor, wms_cursor, 601, warehouses, period, args.out, wms_month)
        extract(cursor, None, 602, warehouses, period, args.out, [])
    (args.out / "extracted_at.txt").write_text(
        datetime.now(timezone(timedelta(hours=8))).isoformat(), encoding="utf-8"
    )
    from reporting import extraction_note
    extraction_note(args.out, "采购日志 601、602", args.month,
                    "仓库 "+"、".join(warehouses)+"。导出含回联的跨期记录。",
                    "先核审核日期和实际收退数量，再按来源行、税率、成本和凭证分别核对。",
                    "WMS 财审取数" if args.skip_wms else "")


if __name__ == "__main__":
    main()
