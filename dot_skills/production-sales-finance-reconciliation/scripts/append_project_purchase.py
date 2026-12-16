"""Add Q21 evidence to an other-stock workbook using the bundled Python workflow."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill


from reporting import VERSION, status


def append_q21(workbook, evidence, month, report=None):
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

    empty = not (docs or costs or vouchers)

    def values(row, side, index):
        raw = row[side]
        return None if raw is None or raw[index] is None else Decimal(raw[index])

    def total(rows, side, index):
        items = [values(row, side, index) for row in rows if row[side] is not None]
        return None if not items or None in items else sum(items, Decimal(0))

    def differs(row, index, tolerance=Decimal(0)):
        a, b = (values(row, side, index) for side in ("source", "target"))
        return a is None or b is None or abs(a - b) > tolerance

    rule = ["Q21", "711", "工厂-项目组自采"]
    both = [r for r in docs if r["source"] is not None and r["target"] is not None]
    only_iom = sum(r["target"] is None for r in docs)
    only_fms = sum(r["source"] is None for r in docs)
    tolerance = Decimal("0.005")

    def compare(name, rows, index, imc=False):
        valid, missing, unequal, single = [], 0, 0, 0
        for r in rows:
            if r["source"] is None or r["target"] is None:
                single += 1
            elif any(values(r,s,i) is None for s in ("source","target") for i in {0,index}):
                missing += 1
            elif index and differs(r,0):
                unequal += 1
            else:
                valid.append(r)
        diff = sum(differs(r,index,tolerance if index else Decimal(0)) for r in valid)
        left_side, right_side = ("source","target") if imc else ("target","source")
        left,right = (total(valid,s,index) for s in (left_side,right_side))
        delta = left-right if valid else None
        if index == 0 and len({r["unit_code"] for r in valid}) > 1:
            left = right = "分单位见明细"
            delta = None
        state = status(len(valid),diff,single+unequal,missing)
        note = f"可比 {len(valid)} 组，差异 {diff} 组"
        if single:
            source_only = sum(r["target"] is None for r in rows)
            note += f"，仅{'IMC' if imc else '库存'} {source_only} 组，仅 FMS {single-source_only} 组"
        if missing:
            note += f"，缺值 {missing} 组"
        if unequal:
            note += f"，数量不等 {unequal} 组"
        if not rows:
            if docs or costs or vouchers:
                state, note = "缺数据","其他环节有记录，需补查本环节"
            else:
                note = "当期无可比业务"
        basis = "IMC / FMS" if imc else "FMS / 库存"
        if report is not None:
            if not empty:
                report.add(name,state,basis,left,right,delta,note,"Q21明细")
        else:
            overview.append([name, "IMC / FMS" if imc else "库存 / FMS", left if imc else right,
                             right if imc else left, f"{state}，{note}"])
        return valid, diff, left, right, delta, [state,note] if report is not None else []

    _,qty_diff,fqty,iqty,qty_delta,qs = compare("Q21 自采数量",docs,0)
    _,amount_diff,fam,iam,amount_delta,cs = compare("Q21 集团成本 301",docs,1)
    compare("Q21 公司成本 305",docs,2)
    comparable,imc_diff,imc_amount,fms_amount,imc_delta,ims = compare("Q21 自采计价成本",costs,1,True)
    linked = sum(bool(row["single_link"] or row["merge_link"]) for row in vouchers)
    unpushed = sum(row["push_status_factory"] == 3 for row in vouchers)
    no_strategy = sum(not row["strategy_match"] for row in vouchers)
    state = "待核" if vouchers else "缺数据" if docs or costs else "无可比记录"
    note = (f"未推送 {unpushed} 条，未匹配策略 {no_strategy} 条。需核实际分录。"
            if vouchers else "缺 FMS 凭证关联证据" if docs or costs else "当期无可比业务")
    if report is not None:
        if not empty:
            report.add("Q21 自采凭证",state,"日志数 / 有凭证关联",len(vouchers),linked,len(vouchers)-linked,note,"Q21明细")
    else:
        overview.append(["Q21 凭证","日志数 / 有凭证关联",len(vouchers),linked,f"{state}，{note}"])
        overview.append([f"Q21 补充技能版本：{VERSION}"])
    workbook["编号与来源"].append([*rule, "实入正品＋残品", "数量、集团与公司成本、凭证", "其他入库原因 6，IMC 55/6"])
    workbook["数量核对"].append([*rule, len(docs), len(both), only_iom, only_fms, qty_diff, iqty, fqty, qty_delta, *qs])
    workbook["成本核对"].append([*rule, len(both)+only_iom, len(both)+only_fms, len(both), iam, fam,
                                 amount_delta, amount_diff, *cs])
    zero = sum(values(r, "source", 1) == values(r, "target", 1) == 0 for r in comparable)
    comparable_ids = {id(r) for r in comparable}
    pending = [r for r in costs if id(r) not in comparable_ids]
    workbook["IMC成本核对"].append([*rule, len(comparable)-imc_diff-zero, zero, fms_amount, imc_amount,
        imc_delta, total(pending, "target", 1), len(pending), *([imc_diff, *ims] if report is not None else [])])

    detail = workbook.create_sheet("Q21明细")
    detail.append(["Q21 工厂-项目组自采（711）", month, "当期无可比业务" if empty else ""])

    def section(header, rows):
        detail.append([])
        detail.append(header)
        for cell in detail[detail.max_row]:
            cell.fill = PatternFill("solid", fgColor="DCE6F1")
            cell.font = Font(bold=True)
            cell.alignment = Alignment(wrap_text=True)
        for row in rows:
            detail.append(row)
            for cell in detail[detail.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"

    section(["区域", "入库单号", "仓库", "货主", "物料", "单位", "IOM数量", "FMS数量", "IOM金额301", "FMS金额301", "IOM金额305", "FMS金额305"],
            ([*(r[k] for k in ("district", "order_code", "warehouse", "owner_code", "goods_code", "unit_code")),
              *(values(r, s, i) for i in range(3) for s in ("source", "target"))] for r in docs))
    section(["区域", "物料", "IMC数量", "FMS数量", "IMC金额", "FMS金额"],
            ([r["district"], r["goods_code"], *(values(r, s, i) for i in range(2) for s in ("source", "target"))] for r in costs))
    section(["日志ID", "入库单号", "未推送", "匹配策略", "关联单推", "关联合推"],
            ([str(r["log_id"]), r["order_code"], r["push_status_factory"] == 3, r["strategy_match"], bool(r["single_link"]), bool(r["merge_link"])] for r in vouchers))
    detail.freeze_panes = "A4"
    for column in "ABCDEFGHIJKL":
        detail.column_dimensions[column].width = 29 if column in "ABEF" else 19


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
