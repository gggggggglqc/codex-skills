"""Read and reconcile factory other-stock logs for Q01–Q21."""

import argparse
import json
from datetime import date
from pathlib import Path

from check_project_purchase import collect, compare as compare_q21
from other_stock import compare, coupling, extract, extract_transfers, workbook
from append_project_purchase import append_q21
from reconciliation_db import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--district", required=True, type=int, help="Q01–Q20 IMC 区域编码")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--analyze-only", action="store_true", help="复用该输出目录的同月份冻结取数")
    args = parser.parse_args()
    first = date.fromisoformat(args.month + "-01")
    last = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    scope = {"month": args.month, "district": args.district}
    for step in (extract, extract_transfers, compare, coupling):
        step.OUT = args.out
    extract.START = coupling.START = first.isoformat()
    extract.END = coupling.END = last.isoformat()
    extract.MONTH = args.month
    extract.DISTRICT = compare.DISTRICT = args.district
    meta = args.out / "scope.json"
    q21 = args.out / "q21.json"
    if args.analyze_only:
        if json.loads(meta.read_text(encoding="utf-8")) != scope:
            parser.error("冻结取数的账期与范围需要和本次参数一致")
        evidence = json.loads(q21.read_text(encoding="utf-8"))
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        with connect(read_timeout=300) as conn, conn.cursor() as cursor:
            extract.fetch(cursor)
            extract_transfers.extract(cursor)
            evidence = {"month": args.month, **compare_q21(*collect(cursor, first, last, args.month))}
            extract.dump("group_coverage", cursor, """
                SELECT psi_group_type, COUNT(*) AS log_count
                FROM fms_cost.psi_factory_other_stock_record
                WHERE business_date >= %s AND business_date < %s
                GROUP BY psi_group_type
            """, (first, last))
        q21.write_text(json.dumps(evidence, ensure_ascii=False, default=str), encoding="utf-8")
        meta.write_text(json.dumps(scope), encoding="utf-8")
    compare.run()
    coupling.run()
    book = workbook.build(args.out, args.month, args.district)
    append_q21(book, evidence, args.month)
    coverage = args.out / "group_coverage.json"
    if coverage.exists():
        for row in json.loads(coverage.read_text(encoding="utf-8")):
            group = row["psi_group_type"]
            if group not in compare.GROUPS and group != 711:
                status = "用分组发生额与凭证核对取证" if group in (734, 735, 736) else "核实配置和来源映射后补核"
                book["核对总览"].append([f"分组 {group}", "当期实际 FMS 日志", None, row["log_count"], status])
    version = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").splitlines()[0]
    book["核对总览"]["A2"] = f"技能版本：{version}"
    book.save(args.out / f"{args.month}_其他出入库核对.xlsx")


if __name__ == "__main__":
    main()
