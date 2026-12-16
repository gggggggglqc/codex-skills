"""Read-only extract for log and voucher reconciliation."""
import json
import argparse
from datetime import date
from reconciliation_db import connect
from pathlib import Path

import pymysql




def write(name, rows):
    (HERE / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8")
    print(name, len(rows), flush=True)


def select(cursor, sql, params=()):
    cursor.execute(sql, params or None)
    return list(cursor.fetchall())


def fetch_in(cursor, sql, keys, batch_size=300):
    values = sorted(set(keys))
    rows = []
    for index in range(0, len(values), batch_size):
        batch = values[index:index + batch_size]
        placeholders = ",".join(["%s"] * len(batch))
        rows.extend(select(cursor, sql.format(keys=placeholders), batch))
    return rows


LOG_FIELDS = """id,psi_group_type,business_code,business_date,stock_type,district,
    psi_in_warehouse_type,psi_out_warehouse_type,in_stock_warehouse_code,out_stock_warehouse_code,
    owner_code,supplier_code,factory_code,push_status_factory,num,cost_price,cargo_damage_cost,
    tax_cost_price,tax_amount,company_cost_price,company_tax_cost_price,company_tax_amount,update_time"""


def run(cursor):
    logs = select(cursor, f"""SELECT {LOG_FIELDS} FROM fms_cost.psi_factory_other_stock_record
        WHERE business_date >= %s AND business_date < %s""", (START, END))
    write("period_logs", logs)

    configs = select(cursor, """SELECT c.id,c.account_book,c.psi_group_type,c.stock_type,
        c.psi_in_warehouse_type,c.psi_out_warehouse_type,c.update_time AS config_updated,
        d.voucher_id,d.account_set_type,d.amount_direction,d.charge_against,d.account_code,
        d.remark,d.amount_field,d.adjust_ids,d.update_time AS line_updated
        FROM fms_cost.psi_group_config c JOIN fms_cost.psi_group_config_detail d ON c.id=d.config_id
        WHERE c.account_book=5 AND c.psi_business_category=2""")
    write("configs", configs)

    period_ids = {str(row["id"]) for row in logs}
    relations_from_logs = fetch_in(cursor, """SELECT batch_number,business_id,operation_number
        FROM fms_cost.psi_merge_voucher_relation WHERE account_set=5 AND psi_business_scene=5
        AND business_id IN ({keys})""", period_ids)
    write("period_relations", relations_from_logs)

    record_fields = """id, key_md5, voucher_date, business_id, voucher_config_id,
        success, k_id, k_number, success_time, finance_pay_amount, create_time"""
    by_period = select(cursor, f"""SELECT {record_fields}
        FROM fms_remote.king_dee_voucher_record WHERE account_book=5 AND business_type=8
        AND voucher_date >= %s AND voucher_date < %s""", (START, END))
    write("period_push_records", by_period)
    batches = {str(row["batch_number"]) for row in relations_from_logs} | {
        row["key_md5"] for row in by_period if row["key_md5"] and str(row["key_md5"]).isdigit()
    }
    relations = fetch_in(cursor, """SELECT batch_number,business_id,operation_number
        FROM fms_cost.psi_merge_voucher_relation WHERE account_set=5 AND psi_business_scene=5
        AND batch_number IN ({keys})""", batches)
    write("batch_relations", relations)

    single_ids = {str(row["business_id"]) for row in by_period if row["business_id"] and str(row["business_id"]).isdigit()}
    all_ids = period_ids | single_ids | {str(row["business_id"]) for row in relations}
    extras = all_ids - period_ids
    peer_logs = fetch_in(cursor, f"""SELECT {LOG_FIELDS} FROM fms_cost.psi_factory_other_stock_record
        WHERE id IN ({{keys}})""", extras)
    write("peer_logs", peer_logs)

    by_id = fetch_in(cursor, f"""SELECT {record_fields}
        FROM fms_remote.king_dee_voucher_record WHERE account_book=5 AND business_type=8
        AND business_id IN ({{keys}})""", all_ids)
    by_batch = fetch_in(cursor, f"""SELECT {record_fields}
        FROM fms_remote.king_dee_voucher_record WHERE account_book=5 AND business_type=8
        AND key_md5 IN ({{keys}})""", batches)
    pushed = {row["id"]: row for row in by_period + by_id + by_batch}
    write("push_records", list(pushed.values()))

    detail = fetch_in(cursor, """SELECT stock_id,code,purchase_company_code,seller_purchase_company_code,
        SUM(num) num,SUM(cost_price) cost_price,SUM(tax_cost_price) tax_cost_price,
        SUM(tax_amount) tax_amount,SUM(company_cost_price) company_cost_price,
        SUM(company_tax_cost_price) company_tax_cost_price,SUM(company_tax_amount) company_tax_amount,
        SUM(cargo_damage_cost) cargo_damage_cost,MAX(update_time) detail_updated
        FROM fms_cost.psi_factory_other_stock_record_detail
        WHERE stock_id IN ({keys}) GROUP BY stock_id,code,purchase_company_code,seller_purchase_company_code""", all_ids)
    write("log_detail", detail)

    population = read_reference(cursor)
    read_vouchers(cursor, pushed.values(), population)
    write("adjustment_orders", select(cursor, """
        SELECT adjust_order_id, adjust_type, status, district, goods_code, company_code, supplier_code, adjust_money
        FROM erp_cost.district_cost_adjust_order
        WHERE adjust_month=%s AND accounting_organization=2
    """, (START[:7],)))


def read_vouchers(cursor, push_records, population):
    voucher_ids = {int(row["k_id"]) for row in push_records if row["k_id"] and str(row["k_id"]).isdigit()}
    voucher_ids.update(int(row["voucher_id"]) for row in population)
    voucher_heads = fetch_in(cursor, """SELECT voucher_id,voucher_no,account_set,account_book_code,org_code,
        business_date,create_time,update_time,resource_no,voucher_resource,fiscal_period,voucher_status
        FROM fms_bill.voucher WHERE voucher_id IN ({keys})""", voucher_ids)
    write("voucher_heads", voucher_heads)
    actual_ids = {row["voucher_id"] for row in voucher_heads}
    voucher_lines = fetch_in(cursor, """SELECT voucher_id,voucher_detail_id,subject_code,currency_code,
        debit_amount,credit_amount,debit_standard_currency_amount,credit_standard_currency_amount,
        exchange_rate,resume,create_time,update_time FROM fms_bill.voucher_detail WHERE voucher_id IN ({keys})""", actual_ids)
    write("voucher_lines", voucher_lines)
    dimensions = fetch_in(cursor, """SELECT voucher_id,voucher_detail_id,accounting_dimension_type,accounting_dimension
        FROM fms_bill.voucher_detail_accounting_dimension WHERE voucher_id IN ({keys})""", actual_ids)
    write("voucher_dimensions", dimensions)


def read_reference(cursor):
    records = json.loads((HERE / "period_logs.json").read_text(encoding="utf-8"))
    owner_codes = {row["owner_code"] for row in records if row["owner_code"]}
    columns = {row["Field"] for row in select(cursor, "SHOW COLUMNS FROM oms_business.owner")}
    candidates = [column for column in ("department_id", "dept_id", "department_code") if column in columns]
    print("owner department columns", candidates, flush=True)
    if not candidates:
        print("owner possible columns", sorted(columns), flush=True)
    else:
        owners = fetch_in(cursor, f"""SELECT code,{candidates[0]} department_id
            FROM oms_business.owner WHERE code IN ({{keys}})""", owner_codes)
        write("owner_reference", owners)
    heads = select(cursor, """SELECT voucher_id,voucher_no,account_set,account_book_code,org_code,
        business_date,create_time,update_time,resource_no,voucher_resource,fiscal_period,voucher_status
        FROM fms_bill.voucher WHERE account_set=5 AND fiscal_period=%s AND voucher_resource=14 AND org_code=%s AND account_book_code=%s""", (FISCAL_PERIOD, ORG, BOOK))
    write("voucher_population", heads)
    return heads


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="只读提取 FMS 日志、推送、策略及凭证明细")
    parser.add_argument('--month', required=True, help='自然月 YYYY-MM')
    parser.add_argument('--fiscal-period', required=True, help='会计期间，例如 YYYY.MM')
    parser.add_argument('--org', required=True, help='产销账套组织')
    parser.add_argument('--book', required=True, help='产销账套账簿')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    start_date = date.fromisoformat(args.month + '-01')
    end_date = date(start_date.year + (start_date.month == 12), start_date.month % 12 + 1, 1)
    START, END = start_date.isoformat(), end_date.isoformat()
    PERIOD = (START, END)
    FISCAL_PERIOD, ORG, BOOK = args.fiscal_period, args.org, args.book
    HERE = args.out
    HERE.mkdir(parents=True, exist_ok=True)
    with connect() as conn, conn.cursor() as cursor:
        run(cursor)
    from reporting import extraction_note
    extraction_note(args.out, "其他出入库凭证", args.month,
                    f"账套 5，组织 {ORG}，账簿 {BOOK}，会计期间 {FISCAL_PERIOD}。",
                    "含成本调整单。核对生效策略、合推批次与实际分录的借贷方向、金额、科目和维度。")
