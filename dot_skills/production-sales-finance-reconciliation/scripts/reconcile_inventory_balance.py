"""Read-only balance and type-level turnover checks for the selected inventory district."""

import argparse
import json
from pathlib import Path

from reconciliation_db import connect


def fetch(cursor, month, district, org, book, period):
    cursor.execute("""
        SELECT order_type, in_out_type, COUNT(*) row_count,
               SUM(balance_num) balance_qty, SUM(balance_amount) balance_amount,
               SUM(income_num) income_qty, SUM(income_amount) income_amount,
               SUM(delivery_num) delivery_qty, SUM(delivery_amount) delivery_amount
        FROM erp_cost.district_inventory_cost_details
        WHERE calculation_month=%s AND district=%s AND accounting_organization=2
        GROUP BY order_type, in_out_type
    """, (month, district))
    ledger = cursor.fetchall()
    cursor.execute("""
        SELECT COUNT(*) row_count, SUM(surplus_amount) closing_amount
        FROM erp_cost.district_stock_cost
        WHERE calculation_month=%s AND district=%s AND accounting_organization=2
    """, (month, district))
    stock = cursor.fetchone()
    scope = (org, book, period)
    cursor.execute("""
        SELECT close_account_status, business_date_start, business_date_end
        FROM fms_bill.term_end_close
        WHERE account_set=5 AND org_code=%s AND account_book_code=%s AND fiscal_period=%s
    """, scope)
    periods = cursor.fetchall()
    cursor.execute("""
        SELECT term_start_standard_currency_balance_debit start_debit,
               term_start_standard_currency_balance_credit start_credit,
               term_end_standard_currency_balance_debit end_debit, term_end_standard_currency_balance_credit end_credit
        FROM fms_bill.term_start_balance
        WHERE account_set=5 AND org_code=%s AND account_book_code=%s AND fiscal_period=%s
          AND subject_code='1403.01' AND currency_code='CNY' AND COALESCE(accounting_dimension,'')=''
    """, scope)
    balances = cursor.fetchall()
    cursor.execute("""
        SELECT v.voucher_status, COUNT(*) row_count,
               SUM(d.debit_standard_currency_amount) debit, SUM(d.credit_standard_currency_amount) credit
        FROM fms_bill.voucher v JOIN fms_bill.voucher_detail d ON v.voucher_id=d.voucher_id
        WHERE v.account_set=5 AND v.org_code=%s AND v.account_book_code=%s AND v.fiscal_period=%s
          AND d.subject_code='1403.01' AND d.currency_code='CNY' AND COALESCE(d.accounting_dimension,'')=''
        GROUP BY v.voucher_status
    """, scope)
    return ledger, stock, periods, balances, cursor.fetchall()


def calculate(ledger, stock, periods, balances, flows):
    opening_imc = [row for row in ledger if row["order_type"] == 1]
    closing_imc = [row for row in ledger if row["order_type"] == 200]
    rollforward = []
    for metric in ("qty", "amount"):
        income = sum(row[f"income_{metric}"] or 0 for row in ledger)
        delivery = sum(row[f"delivery_{metric}"] or 0 for row in ledger)
        opening = sum(row[f"balance_{metric}"] or 0 for row in opening_imc) if opening_imc else None
        closing = sum(row[f"balance_{metric}"] or 0 for row in closing_imc) if closing_imc else None
        check = opening + income - delivery if opening is not None else None
        rollforward.append({"metric": metric, "opening": opening, "income": income, "delivery": delivery,
                            "calculated_closing": check, "closing": closing,
                            "difference": closing-check if closing is not None and check is not None else None})
    totals = {
        "rollforward": rollforward, "stock_cost": stock, "order_type_details": ledger,
        "accounting_period": periods, "ledger_rows": balances, "voucher_occurrence_by_status": flows,
    }
    if len(periods) != 1 or len(balances) != 1:
        return {**totals, "status": "会计期间或空维度余额行缺失／不唯一"}
    balance = balances[0]
    closed = periods[0]["close_account_status"] == 1
    prefix = "end_" if closed else "start_"
    if any(balance[prefix+k] is None for k in ("debit","credit")):
        return {**totals, "status": "总账借方或贷方余额缺失"}
    if closed:
        net = balance["end_debit"] - balance["end_credit"]
    else:
        if not flows or any(None in (r["debit"],r["credit"]) for r in flows if r["voucher_status"] == 3):
            return {**totals, "status": "未结账且凭证或过账金额缺失，保留期初待核"}
        posted = sum(r["debit"] - r["credit"] for r in flows if r["voucher_status"] == 3)
        net = balance["start_debit"] - balance["start_credit"] + posted
    return {
        **totals, "ledger_mode": "正式期末" if closed else "期初＋过账分录暂算",
        "ledger_net": net, "stock_minus_ledger": stock["closing_amount"] - net if stock["closing_amount"] is not None else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="计价月 YYYY-MM")
    parser.add_argument("--district", required=True, type=int)
    parser.add_argument("--org", required=True)
    parser.add_argument("--book", required=True)
    parser.add_argument("--fiscal-period", required=True, help="会计期间 YYYY.MM")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取数据时间戳")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    with connect() as conn, conn.cursor() as cursor:
        results = calculate(*fetch(cursor, args.month, args.district, args.org, args.book, args.fiscal_period))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    from check_summaries import inventory_report
    from datetime import datetime
    data = {"month":args.month, "district":args.district, "org":args.org, "book":args.book,
            "fiscal_period":args.fiscal_period, **results,
            "queried_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    args.out.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
    inventory_report(data, args.out)
    from inventory_balance_output import render
    render(args.out, stamp=args.stamp)
