"""Read-only extract for log and voucher reconciliation."""
import csv
import json
import argparse
from datetime import date
from reconciliation_db import connect
from pathlib import Path

import pymysql


GROUPS = "(801,802,803,804,805)"
TABLE = "fms_cost.psi_factory_product_business"
SCOPE = f"business_date >= %s AND business_date < %s AND psi_group_type IN {GROUPS}"
FIELDS = """flow_code,psi_group_type,business_date,factory_code,warehouse_code,stock_type,owner_code,
    supplier_code,purchase_company_code,seller_purchase_company_code,psi_in_warehouse_type,psi_out_warehouse_type,
    num,production_cost,production_tax_cost,cost_tax_amount,company_cost_price,company_tax_cost_price,
    company_tax_amount,outsourcing_not_tax_freight_price,outsourcing_tax_freight_price,outsourcing_tax_amount,
    company_outsourcing_not_tax_freight_price,company_outsourcing_tax_freight_price,
    company_outsourcing_tax_amount,update_time"""
HEADS = """voucher_id,voucher_no,account_set,account_book_code,org_code,business_date,create_time,
    update_time,resource_no,voucher_resource,fiscal_period,voucher_status"""
LINES = """voucher_id,voucher_detail_id,subject_code,currency_code,debit_amount,credit_amount,
    debit_standard_currency_amount,credit_standard_currency_amount,exchange_rate,resume,create_time,update_time"""
PUSH = """id,key_md5,voucher_date,business_id,voucher_config_id,success,k_id,k_number,success_time,
    finance_pay_amount,create_time"""
RELATION = "batch_number,business_id,operation_number"


def select(cursor, sql, params=None):
    cursor.execute(sql, params or None)
    return list(cursor.fetchall())


def fetch_in(cursor, sql, keys, batch_size=300):
    values = sorted({str(value) for value in keys if value is not None and value != ""})
    rows = []
    for offset in range(0, len(values), batch_size):
        batch = values[offset:offset + batch_size]
        rows.extend(select(cursor, sql.format(keys=",".join(["%s"] * len(batch))), batch))
    return rows


def save(name, rows):
    (HERE / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8")
    print(name, len(rows), flush=True)


def run(cursor):
    summary = select(cursor, f"""SELECT id,push_status_factory,{FIELDS}
        FROM {TABLE}_summary WHERE {SCOPE}""", PERIOD)
    save("period_summary", summary)
    configs = select(cursor, f"""SELECT c.id,c.account_book,c.psi_group_type,c.stock_type,
        c.psi_in_warehouse_type,c.psi_out_warehouse_type,c.update_time AS config_updated,
        d.voucher_id,d.account_set_type,d.amount_direction,d.charge_against,d.account_code,
        d.remark,d.amount_field,d.adjust_ids,d.update_time AS line_updated
        FROM fms_cost.psi_group_config c JOIN fms_cost.psi_group_config_detail d ON c.id=d.config_id
        WHERE c.account_book=5 AND c.psi_business_category=2 AND c.psi_group_type IN {GROUPS}""")
    save("configs", configs)
    heads = select(cursor, f"""SELECT {HEADS} FROM fms_bill.voucher WHERE account_set=5
        AND voucher_resource=16 AND fiscal_period=%s AND account_book_code=%s AND org_code=%s""", (FISCAL_PERIOD, BOOK, ORG))
    save("voucher_population", heads)
    push_period = select(cursor, f"""SELECT {PUSH} FROM fms_remote.king_dee_voucher_record
        WHERE account_book=5 AND business_type=10 AND voucher_date >= %s AND voucher_date < %s""", PERIOD)
    push_where = "FROM fms_remote.king_dee_voucher_record WHERE account_book=5 AND business_type=10"
    push_by_voucher = fetch_in(cursor, f"SELECT {PUSH} {push_where} AND k_id IN ({{keys}})",
                               [head["voucher_id"] for head in heads])
    relation_sql = f"""SELECT {RELATION} FROM fms_cost.psi_merge_voucher_relation
        WHERE account_set=5 AND psi_business_scene=6"""
    flows = {row["flow_code"] for row in summary}
    relations = fetch_in(cursor, relation_sql + " AND business_id IN ({keys})", flows)
    save("period_relations", relations)
    batches = {row["batch_number"] for row in relations}
    batches.update(row["key_md5"] for row in push_period + push_by_voucher
                   if row["key_md5"] and row["key_md5"].isdigit())
    batch_relations = fetch_in(cursor, relation_sql + " AND batch_number IN ({keys})", batches)
    save("batch_relations", batch_relations)
    flows.update(row["business_id"] for row in batch_relations)
    flows.update(row["business_id"] for row in push_period + push_by_voucher if row["business_id"])
    peers = fetch_in(cursor, f"""SELECT id,push_status_factory,{FIELDS} FROM {TABLE}_summary
        WHERE flow_code IN ({{keys}})""", flows - {row["flow_code"] for row in summary})
    save("peer_summary", peers)
    pushes = {row["id"]: row for row in push_period + push_by_voucher}
    for field, keys in (("business_id", flows), ("key_md5", batches)):
        pushes.update((row["id"], row) for row in fetch_in(
            cursor, f"SELECT {PUSH} {push_where} AND {field} IN ({{keys}})", keys
        ))
    save("push_records", list(pushes.values()))
    voucher_ids = {head["voucher_id"] for head in heads} | {
        row["k_id"] for row in pushes.values() if row["k_id"]
    }
    heads = fetch_in(cursor, f"SELECT {HEADS} FROM fms_bill.voucher WHERE voucher_id IN ({{keys}})",
                     voucher_ids)
    save("voucher_heads", heads)
    actual_ids = {head["voucher_id"] for head in heads}
    save("voucher_lines", fetch_in(
        cursor, f"SELECT {LINES} FROM fms_bill.voucher_detail WHERE voucher_id IN ({{keys}})", actual_ids
    ))
    save("voucher_dimensions", fetch_in(cursor, """SELECT voucher_id,voucher_detail_id,
        accounting_dimension_type,accounting_dimension FROM fms_bill.voucher_detail_accounting_dimension
        WHERE voucher_id IN ({keys})""", actual_ids))
    save("summary_detail_by_company", fetch_in(cursor, f"""SELECT flow_code,purchase_company_code,
        COUNT(*) AS line_count,SUM(num) AS num,SUM(production_cost) AS production_cost,
        SUM(production_tax_cost) AS production_tax_cost,
        SUM(company_cost_price) AS company_cost_price,
        SUM(outsourcing_not_tax_freight_price) AS outsourcing_not_tax_freight_price,
        SUM(company_outsourcing_not_tax_freight_price) AS company_outsourcing_not_tax_freight_price
        FROM {TABLE}_summary_detail WHERE flow_code IN ({{keys}}) GROUP BY flow_code,purchase_company_code""",
        flows))
    save("record_by_flow", select(cursor, f"""SELECT flow_code,psi_group_type,COUNT(*) AS record_count,
        COUNT(DISTINCT business_code) AS bill_count, SUM(num) AS num,SUM(production_cost) AS production_cost,
        SUM(production_tax_cost) AS production_tax_cost,MAX(update_time) AS max_record_updated,
        SUM(company_cost_price) AS company_cost_price,
        SUM(outsourcing_not_tax_freight_price) AS outsourcing_not_tax_freight_price,SUM(
        company_outsourcing_not_tax_freight_price) AS company_outsourcing_not_tax_freight_price
        FROM {TABLE}_record WHERE {SCOPE} GROUP BY flow_code,psi_group_type""", PERIOD))


def records(connection):
    with connection.cursor(pymysql.cursors.SSCursor) as cursor:
        cursor.execute(f"""SELECT h.record_id,h.flow_code,h.psi_group_type,h.business_date,h.business_code,
            h.factory_code,h.warehouse_code,h.stock_type,h.owner_code,h.supplier_code,h.purchase_company_code,
            h.seller_purchase_company_code,d.id AS detail_id,d.material_code,d.unit_code,d.num,
            d.production_cost,d.production_tax_cost,d.company_cost_price,d.outsourcing_not_tax_freight_price,
            d.company_outsourcing_not_tax_freight_price
            FROM {TABLE}_record h JOIN {TABLE}_record_detail d ON d.record_id=h.record_id
            WHERE h.business_date >= %s AND h.business_date < %s AND h.psi_group_type IN {GROUPS}""", PERIOD)
        with (HERE / "record_detail.csv").open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(column[0] for column in cursor.description)
            count = 0
            for row in cursor:
                writer.writerow(row)
                count += 1
        print("record_detail", count, flush=True)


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
    extraction_note(args.out, "生产凭证", args.month,
                    f"账套 5，组织 {ORG}，账簿 {BOOK}，会计期间 {FISCAL_PERIOD}。",
                    "按生效策略和完整合推批次复算金额，逐项对照实际分录的借贷方向、科目和维度。")
