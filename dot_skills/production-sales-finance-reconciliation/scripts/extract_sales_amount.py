"""Extract traceable sales amounts, original inventory prices and voucher evidence."""
import argparse
import re
from contextlib import closing
from pathlib import Path

from reconciliation_db import connect
from trade_extract import distinct, fetch, keyed, prepare_output, save_json, validate_month

GROUPS = "443,444,445,446,459"
LOG_COLS = """id,psi_group_type,business_date,owner_code,company_nature,stock_type,
psi_out_warehouse_type,psi_in_warehouse_type,business_type,purchase_company_code,
seller_purchase_company_code,factory_code,push_status_factory,update_time,
total_cost_amount_no_tax,total_cost_amount_include_tax,total_cost_amount_tax,company_cost_price,
company_cost_price_include_tax,company_cost_price_tax,refund_cost,refund_cost_include_tax,refund_cost_tax,
income_fee,income_fee_no_tax,income_fee_tax,refund_amount,refund_amount_no_tax,refund_amount_tax,
point_refund_amount_no_tax,point_refund_amount_tax,pay_amount,pay_no_tax_amount,pay_tax_amount,
purchase_price,purchase_price_no_tax,purchase_price_tax,out_warehouse_amount,out_warehouse_sale_tax,
out_warehouse_sale_no_tax,out_warehouse_purchase_tax,out_warehouse_purchase_no_tax,
rebate_amount,rebate_amount_tax,rebate_amount_no_tax,rebate_amount_point_tax,rebate_amount_point_no_tax"""
PUSH_COLS = """id,key_md5,voucher_date,business_id,voucher_config_id,
success,k_id,k_number,success_time,finance_pay_amount,create_time"""
REL_SELECT = """SELECT batch_number,business_id,operation_number FROM fms_cost.psi_merge_voucher_relation
WHERE account_set=5 AND psi_business_scene=3 AND """
PUSH_SELECT = f"""SELECT {PUSH_COLS} FROM fms_remote.king_dee_voucher_record
WHERE account_book=5 AND business_type=9 AND """
DETAIL_AMOUNT_FIELDS = LOG_COLS[LOG_COLS.index("total_cost_amount_no_tax"):]
OUTBOUND = re.compile(r"his_produce_sale_outbound_order(_detail)?_(\d{4})")


def outbound_sources(cursor, ids):
    if not ids:
        return []
    table_names = fetch(cursor, """SELECT table_name AS archive_table FROM information_schema.tables
        WHERE table_schema='erp_iom' AND table_name REGEXP '^his_produce_sale_outbound_order(_detail)?_[0-9]{4}$'""")
    history = {}
    for row in table_names:
        match = OUTBOUND.fullmatch(row["archive_table"])
        if match:
            history.setdefault(match[2], set()).add(match[1])
    variants = [("", ""), *(("his_", f"_{year}") for year, tables in sorted(history.items())
                              if tables == {None, "_detail"})]
    rows = []
    for prefix, suffix in variants:
        matches = keyed(cursor, f"""SELECT d.delivery_order_detail_id AS source_id,
            d.outbound_order_id AS iom_doc,d.outbound_order_detail_id AS iom_line,h.status AS iom_status,
            h.billing_time,h.finish_time,h.warehouse_code AS iom_warehouse,d.material_code AS iom_material,
            d.actual_num AS iom_good_qty,d.actual_defective_num AS iom_bad_qty,d.cost_price,
            d.company_cost_price AS company_unit_cost,d.cost_source,d.tax_freight_price,d.no_tax_freight_price
            FROM erp_iom.{prefix}produce_sale_outbound_order_detail{suffix} d
            JOIN erp_iom.{prefix}produce_sale_outbound_order{suffix} h ON h.outbound_order_id=d.outbound_order_id
            WHERE d.delivery_order_detail_id IN ({{keys}})""", ids)
        rows.extend(dict(row, source_table=f"{prefix}produce_sale_outbound_order_detail{suffix}") for row in matches)
    return rows


def extract_sources(cursor, period, out):
    sales = fetch(cursor, f"""SELECT id,psi_group_type AS grp,record_id,business_code AS doc,
        sub_business_code AS line,cost_price_source_id,business_date,factory_code,out_warehouse_code,
        in_warehouse_code,owner_code,goods_code,actual_num,refund_num,
        company_cost_price,total_cost_amount_no_tax,refund_cost,income_fee,income_fee_no_tax,income_fee_tax,
        refund_amount,refund_amount_no_tax,refund_amount_tax,point_refund_amount_no_tax,point_refund_amount_tax
        FROM fms_cost.psi_factory_sales WHERE business_date >= %s AND business_date < %s
          AND psi_group_type IN ({GROUPS})""", period)
    save_json(out, "sales", sales)
    ids = {group: {row["cost_price_source_id"] for row in sales if row["grp"] == group}
           for group in (443, 444, 445, 446, 459)}
    outbound = ids[443] | ids[444]
    delivery = keyed(cursor, """SELECT d.detail_id,d.delivery_order_id,d.sku_code,d.material_code,d.actual_delivery_num,
        d.freight_price,d.no_tax_freight_price,d.base_unit_code,h.delivery_time,h.receive_date,h.order_status
        FROM mes_order.delivery_order_detail d
        JOIN mes_order.delivery_order h ON d.delivery_order_id=h.delivery_order_id
        WHERE d.detail_id IN ({keys})""",
        (key for row in sales if row["grp"] in (443, 444) for key in (row["line"], row["cost_price_source_id"])))
    save_json(out, "mes_delivery", delivery)
    save_json(out, "iom_outbound", outbound_sources(cursor, outbound - {None, ""}))
    reject = keyed(cursor, """SELECT d.detail_id AS source_id,d.reject_order_detail_id AS mes_source_id,
        d.stock_order_id AS iom_doc,d.detail_id AS iom_line,h.order_status AS iom_status,h.billing_time,h.finish_time,
        h.warehouse_code AS iom_warehouse,d.material_code AS iom_material,d.actual_num AS iom_good_qty,
        d.defective_actual_num AS iom_bad_qty,d.cost_price,d.company_cost_price AS company_unit_cost,d.cost_source
        FROM erp_iom.delivery_reject_stock_order_detail d
        JOIN erp_iom.delivery_reject_stock_order h ON h.stock_order_id=d.stock_order_id
        WHERE d.detail_id IN ({keys})""", ids[445])
    save_json(out, "iom_reject", reject)
    save_json(out, "mes_reject", keyed(cursor, """SELECT detail_id,actual_num,freight_price,no_tax_freight_price
        FROM mes_order.reject_order_detail WHERE detail_id IN ({keys})""", (r["mes_source_id"] for r in reject)))
    save_json(out, "iom_return", keyed(cursor, """SELECT d.inbound_order_detail_id AS source_id,
        d.return_order_detail_id AS mes_source_id,d.tax_freight_price,d.no_tax_freight_price,
        d.inbound_order_id AS iom_doc,d.inbound_order_detail_id AS iom_line,h.status AS iom_status,h.billing_time,
        h.finish_time,h.warehouse_code AS iom_warehouse,d.material_code AS iom_material,d.actual_num AS iom_good_qty,
        d.actual_defective_num AS iom_bad_qty,d.cost_price,d.company_cost_price AS company_unit_cost,d.cost_source
        FROM erp_iom.produce_sale_return_inbound_order_detail d
        JOIN erp_iom.produce_sale_return_inbound_order h ON h.inbound_order_id=d.inbound_order_id
        WHERE d.inbound_order_detail_id IN ({keys})""", ids[446]))
    damage = keyed(cursor, """SELECT CAST(d.id AS CHAR) AS source_id,h.reason,h.external_order_id,
        d.stock_order_code AS iom_doc,d.id AS iom_line,h.status AS iom_status,h.billing_time,
        h.warehouse_code AS iom_warehouse,d.goods_code AS iom_material,d.actual_num AS iom_good_qty,
        d.defective_actual_num AS iom_bad_qty,d.cost_price,d.company_cost_price AS company_unit_cost,d.cost_source
        FROM erp_iom.stock_order_detail d JOIN erp_iom.stock_order h ON h.stock_order_code=d.stock_order_code
        WHERE d.id IN ({keys})""", (key for key in ids[459] if str(key).isdigit()))
    save_json(out, "iom_damage", damage)
    save_json(out, "mes_damage", keyed(cursor, """SELECT detail_id,delivery_order_id,sku_code,material_code,
        freight_price,no_tax_freight_price FROM mes_order.delivery_order_detail WHERE delivery_order_id IN ({keys})""",
        (r["external_order_id"] for r in damage if r["reason"] == 55)))
    save_json(out, "srm_damage", keyed(cursor, """SELECT sub_refund_id,refund_id,goods_code,tax_price,refund_price
        FROM srm_ops.sub_refund_order WHERE refund_id IN ({keys})""",
        (r["external_order_id"] for r in damage if r["reason"] == 56)))


def extract_vouchers(cursor, period, out):
    logs = fetch(cursor, f"""SELECT {LOG_COLS} FROM fms_cost.psi_factory_sales_record
        WHERE business_date >= %s AND business_date < %s AND psi_group_type IN ({GROUPS})""", period)
    save_json(out, "sales_logs", logs)
    configs = fetch(cursor, f"""SELECT c.id,c.account_book,c.stock_type,c.psi_group_type,c.business_scene,
        c.business_type,c.psi_out_warehouse_type,c.psi_in_warehouse_type,c.owner_code,c.company_nature,
        c.update_time AS config_updated,d.voucher_id,d.voucher_name,d.account_set_type,d.amount_direction,
        d.charge_against,d.account_code,d.amount_field,d.adjust_ids,d.update_time AS line_updated
        FROM fms_cost.psi_group_config c JOIN fms_cost.psi_group_config_detail d ON c.id=d.config_id
        WHERE c.account_book=5 AND c.psi_business_category=2 AND c.business_scene=3
          AND c.psi_group_type IN ({GROUPS})""")
    save_json(out, "sales_configs", configs)
    ids = {str(row["id"]) for row in logs}
    initial = keyed(cursor, REL_SELECT + "business_id IN ({keys})", ids)
    batches = {row["batch_number"] for row in initial}
    relations = keyed(cursor, REL_SELECT + "batch_number IN ({keys})", batches)
    all_ids = ids | {str(row["business_id"]) for row in relations}
    peers = keyed(cursor, f"SELECT {LOG_COLS} FROM fms_cost.psi_factory_sales_record WHERE id IN ({{keys}})", all_ids - ids)
    direct = keyed(cursor, PUSH_SELECT + "business_id IN ({keys})", all_ids)
    merged = keyed(cursor, PUSH_SELECT + "key_md5 IN ({keys})", batches)
    pushes = distinct(direct + merged, "id")
    for name, rows in (("sales_batch_relations", relations), ("sales_batch_peer_logs", peers), ("sales_voucher_pushes", pushes)):
        save_json(out, name, rows)
    save_json(out, "sales_log_details", keyed(cursor, f"""SELECT id,record_id,goods_code,out_warehouse_code,
        in_warehouse_code,department_id,{DETAIL_AMOUNT_FIELDS} FROM fms_cost.psi_factory_sales_record_detail
        WHERE record_id IN ({{keys}})""", all_ids))

    heads = keyed(cursor, """SELECT voucher_id,voucher_no,account_set,account_book_code,org_code,business_date,
        create_time,update_time,resource_no,voucher_resource,fiscal_period,voucher_status
        FROM fms_bill.voucher WHERE account_set=5 AND voucher_id IN ({keys})""",
        (row["k_id"] for row in pushes if str(row["k_id"]).isdigit()))
    save_json(out, "sales_voucher_heads", heads)
    voucher_ids = {row["voucher_id"] for row in heads}
    save_json(out, "sales_voucher_lines", keyed(cursor, """SELECT voucher_id,voucher_detail_id,subject_code,currency_code,
        debit_amount,credit_amount,debit_standard_currency_amount,credit_standard_currency_amount,exchange_rate,
        resume,create_time,update_time FROM fms_bill.voucher_detail WHERE voucher_id IN ({keys})""", voucher_ids))
    save_json(out, "sales_voucher_dimensions", keyed(cursor, """SELECT voucher_id,voucher_detail_id,accounting_dimension_type,
        accounting_dimension FROM fms_bill.voucher_detail_accounting_dimension WHERE voucher_id IN ({keys})""", voucher_ids))
    save_json(out, "sales_voucher_merge_lines", keyed(cursor, """SELECT batch_number,account_set,org_code,account_book_code,
        subject_code,currency_code,accounting_dimension,offset_detail,balance_direct,COUNT(*) AS rows_n,
        SUM(debit_standard_currency_amount) AS debit_amt,SUM(credit_standard_currency_amount) AS credit_amt
        FROM fms_bill.voucher_merge_detail WHERE account_set=5 AND batch_number IN ({keys})
        GROUP BY batch_number,account_set,org_code,account_book_code,subject_code,currency_code,
                 accounting_dimension,offset_detail,balance_direct""", batches))


def extract_imc(cursor, months, district, organization, out):
    rows = keyed(cursor, """SELECT calculation_month,district,accounting_organization,order_type,order_reason,cost_source,
        warehouse_code,goods_code,in_out_type,COUNT(*) AS rows_n,SUM(income_num) AS income_qty,
        SUM(income_amount) AS income_amount,SUM(delivery_num) AS delivery_qty,SUM(delivery_amount) AS delivery_amount
        FROM erp_cost.district_inventory_cost_details
        WHERE district=%s AND accounting_organization=%s AND calculation_month IN ({keys})
          AND (order_type IN (167,69,67) OR (order_type=55 AND order_reason IN (55,56)))
        GROUP BY calculation_month,district,accounting_organization,order_type,order_reason,cost_source,
                 warehouse_code,goods_code,in_out_type""", months, (district, organization))
    save_json(out, "sales_imc_keys", rows)


def main():
    parser = argparse.ArgumentParser(description="提取销售成本、交易金额、IMC 和产销核算凭证")
    parser.add_argument("--month", required=True, help="业务月份 YYYY-MM")
    parser.add_argument("--out", required=True, type=Path, help="取数输出目录")
    parser.add_argument("--section", action="append", choices=("source", "imc", "voucher"), help="指定提取范围，默认三项")
    parser.add_argument("--district", type=int, help="IMC 区域编码")
    parser.add_argument("--accounting-organization", type=int, help="IMC 核算组织编码")
    parser.add_argument("--imc-month", action="append", default=[], help="跨期补取的 IMC 月份，可重复指定")
    args = parser.parse_args()
    period = validate_month(parser, args.month)
    sections = args.section or ("source", "imc", "voucher")
    if "imc" in sections and (args.district is None or args.accounting_organization is None):
        parser.error("IMC 提取需指定 --district 和 --accounting-organization")
    for month in args.imc_month:
        validate_month(parser, month)
    prepare_output(parser, args.out)
    with closing(connect()) as connection, connection.cursor() as cursor:
        if "source" in sections:
            extract_sources(cursor, period, args.out)
        if "imc" in sections:
            extract_imc(cursor, [args.month, *args.imc_month], args.district, args.accounting_organization, args.out)
        if "voucher" in sections:
            extract_vouchers(cursor, period, args.out)
    from reporting import extraction_note
    extraction_note(args.out, "销售金额", args.month,
                    "已选范围 "+"、".join({"source":"交易来源","imc":"计价成本","voucher":"凭证"}[s] for s in sections),
                    "核对原单数量及金额后，分别复算库存成本、收入和成本结转分录。")


if __name__ == "__main__":
    main()
