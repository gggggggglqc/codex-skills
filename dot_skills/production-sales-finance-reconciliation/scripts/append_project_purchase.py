"""Add Q21 evidence to an other-stock workbook using the bundled Python workflow."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill


def append_q21(workbook, evidence, month):
    if evidence["month"] != month:
        raise ValueError("Q21 数据月份与工作簿期间不符")
    overview = workbook["核对总览"]
    title = str(overview["A1"].value)
    if month not in title and f"{month[:4]}年{int(month[5:])}月" not in title:
        raise ValueError("工作簿标题的月份与参数不符")
    if any(row[0] == "Q21" for row in workbook["编号与来源"].values):
        raise ValueError("工作簿已包含 Q21")
    overview["A1"] = title.replace("Q01–Q20", "Q01–Q21")
    docs, costs, vouchers = (evidence[name] for name in ("documents", "imc_materials", "vouchers"))

    def values(row, side, index):
        raw = row[side]
        return None if raw is None or raw[index] is None else Decimal(raw[index])

    def total(rows, side, index):
        items = [values(row, side, index) for row in rows if row[side] is not None]
        return None if None in items else sum(items, Decimal(0))

    def differs(row, index, tolerance=Decimal(0)):
        a, b = (values(row, side, index) for side in ("source", "target"))
        return a is None or b is None or abs(a - b) > tolerance

    rule = ["Q21", "711", "工厂-项目组自采"]
    comparable = [row for row in costs if not differs(row, 0) and all(values(row, side, 1) is not None for side in ("source", "target"))]
    both = [row for row in docs if row["source"] is not None and row["target"] is not None]
    tolerance = Decimal("0.005")
    qty_diff = sum(differs(row, 0) for row in both)
    amount_diff = sum(differs(row, 1, tolerance) for row in both)
    imc_diff = sum(differs(row, 1, tolerance) for row in comparable)
    iqty, fqty = (total(docs, side, 0) for side in ("source", "target"))
    iam, fam = (total(docs, side, 1) for side in ("source", "target"))
    imc_amount, fms_amount = (total(comparable, side, 1) for side in ("source", "target"))
    if len({row["unit_code"] for row in docs if row["unit_code"]}) > 1:
        iqty = fqty = "按单位见明细"
    linked = sum(bool(row["single_link"] or row["merge_link"]) for row in vouchers)
    unpushed = sum(row["push_status_factory"] == 3 for row in vouchers)
    no_strategy = sum(not row["strategy_match"] for row in vouchers)
    for row in (
        ["Q21 数量", "工厂同期业务", iqty, fqty, "当期无业务" if not docs else f"单边 {len(docs)-len(both)} 键，数量差 {qty_diff} 键"],
        ["Q21 成本（301）", "IOM ↔ FMS", iam, fam, "当期无业务" if not docs else f"单边 {len(docs)-len(both)} 键，金额差 {amount_diff} 键"],
        ["Q21 IMC成本", "区域／物料", imc_amount, fms_amount, "当期无业务" if not costs else f"可比 {len(comparable)} 键，金额差 {imc_diff} 键，待核 {len(costs)-len(comparable)} 键"],
        ["Q21 凭证", "产销核算账套", len(vouchers), linked, f"未推送 {unpushed} 条，缺匹配策略 {no_strategy} 条" if vouchers else "无 FMS 日志"],
    ):
        overview.append(row)
    workbook["编号与来源"].append([*rule, "实入正品＋残品", "数量、金额、凭证", "其他入库原因 6；IMC 55/6"])
    workbook["数量核对"].append([*rule, len(docs), len(both), sum(r["target"] is None for r in docs),
        sum(r["source"] is None for r in docs), qty_diff, iqty, fqty,
        fqty-iqty if isinstance(iqty, Decimal) and isinstance(fqty, Decimal) else None])
    workbook["成本核对"].append([*rule, sum(r["source"] is not None for r in docs), sum(r["target"] is not None for r in docs),
        len(both), iam, fam, fam-iam if iam is not None and fam is not None else None,
        sum(not differs(row, 0) and differs(row, 1, tolerance) for row in both)])
    zero = sum(values(r, "source", 1) == values(r, "target", 1) == 0 for r in comparable)
    workbook["IMC成本核对"].append([*rule, len(comparable)-imc_diff-zero, zero, fms_amount, imc_amount,
        imc_amount-fms_amount, total([r for r in costs if r not in comparable], "target", 1), None])

    detail = workbook.create_sheet("Q21明细")
    detail.append(["Q21 工厂-项目组自采（711）", month])

    def section(header, rows):
        detail.append([])
        detail.append(header)
        for cell in detail[detail.max_row]:
            cell.fill = PatternFill("solid", fgColor="DCE6F1")
            cell.font = Font(bold=True)
            cell.alignment = Alignment(wrap_text=True)
        for row in rows:
            detail.append(row)

    section(["区域", "入库单号", "仓库", "货主", "物料", "单位", "IOM数量", "FMS数量", "IOM金额301", "FMS金额301", "IOM金额305", "FMS金额305"],
            ([*(r[k] for k in ("district", "order_code", "warehouse", "owner_code", "goods_code", "unit_code")),
              *(values(r, s, i) for i in range(3) for s in ("source", "target"))] for r in docs))
    section(["区域", "物料", "IMC数量", "FMS数量", "IMC金额", "FMS金额"],
            ([r["district"], r["goods_code"], *(values(r, s, i) for i in range(2) for s in ("source", "target"))] for r in costs))
    section(["日志ID", "入库单号", "未推送", "匹配策略", "关联单推", "关联合推"],
            ([str(r["log_id"]), r["order_code"], r["push_status_factory"] == 3, r["strategy_match"], bool(r["single_link"]), bool(r["merge_link"])] for r in vouchers))
    detail.freeze_panes = "A4"
    for column in "ABCDEFGHIJKL":
        detail.column_dimensions[column].width = 28 if column == "B" else 18


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("month")
    args = parser.parse_args()
    if args.base.resolve() == args.out.resolve():
        parser.error("修订版请使用新文件名")
    book = load_workbook(args.base)
    append_q21(book, json.loads(args.evidence.read_text(encoding="utf-8")), args.month)
    book.save(args.out)
