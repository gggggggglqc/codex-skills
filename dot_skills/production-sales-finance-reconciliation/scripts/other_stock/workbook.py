import csv

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

from pathlib import Path

def read(directory, name):
    p = directory/f"{name}.csv"
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

NAMES = {"705":"报损出库","728":"生产报废","742":"残品维修出库","743":"调拨出库","730":"发货领用",
 "707":"集团领用出库","704":"库存调整出库","724":"盘亏出库","732":"生产领用","729":"售后领用",
 "733":"行政领用","706":"样品领用出库","746":"生产销售发货-拒收退货","745":"调拨拒收入库",
 "741":"调拨入库","715":"返修入库","719":"供应商赠品入库","714":"库存调整入库","723":"盘盈入库单","740":"维修入库"}
QTY = {"705":"实出残品","728":"实出残品","742":"实出残品","743":"实出正品","730":"实出正品","707":"实出正品",
 "704":"实出正品","724":"实出正品","732":"实出正品","729":"实出正品","733":"实出正品","706":"实出正品",
 "746":"实入正品","745":"实入正品","741":"实入正品","715":"实入正品+残品","719":"实入正品","714":"实入正品",
 "723":"实入正品","740":"实入正品"}
AMOUNT_GROUPS = {"705","728","743","730","707","704","724","732","729","733","706","746","745","741","715","714","723"}

def num(v):
    try: return float(v)
    except: return 0.0

head_fill = PatternFill("solid", fgColor="DCE6F1")
head_font = Font(bold=True)

def style(ws, widths):
    for i,w in enumerate(widths,1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for c in ws[1]:
        c.fill = head_fill; c.font = head_font
    ws.freeze_panes = "A2"

def build(directory: Path, month: str, district: int):
    wb = Workbook()
    qs = read(directory, "q_summary")
    imc = read(directory, "imc_rule_summary")
    bsum = read(directory, "b_summary")
    diffs = read(directory, "q_source_log_differences")

    # ---------- 核对总览 ----------
    ws = wb.active; ws.title = "核对总览"
    ws.append([f"{month} 产销核算 其他出入库日志核对（Q01–Q20）"])
    ws.append([])
    tot_qty_keys = sum(int(r.get("quantity_keys") or 0) for r in qs)
    qty_diff_keys = sum(int(r.get("quantity_diff_keys") or 0) for r in qs)
    iom_only = sum(int(r.get("iom_only_keys") or 0) for r in qs)
    fms_only = sum(int(r.get("fms_only_keys") or 0) for r in qs)
    iom_q = sum(num(r.get("iom_quantity")) for r in qs)
    fms_q = sum(num(r.get("fms_quantity")) for r in qs)
    cost_both_equal = sum(int(r.get("cost_both_equal_qty_diff_cent_keys") or 0) for r in qs)
    cost_iom = sum(num(r.get("cost_iom_amount")) for r in qs)
    cost_fms = sum(num(r.get("cost_fms_amount")) for r in qs)
    imc_ok = sum(int(r.get("金额按分一致") or 0) for r in imc)
    imc_zero = sum(int(r.get("双方零金额") or 0) for r in imc)
    imc_pending = sum(int(r.get("IMC桶有其他来源或跨组") or 0) for r in imc)
    imc_diff = sum(int(r.get("金额差异超分") or 0) for r in imc)

    ws.append(["核对项","关键维度","来源值(IOM/库存)","对侧值(FMS)","差额或状态"])
    overview = [
     ["Q01–Q20 数量",f"生产委外仓+物料仓，账务日 {month}", f"{tot_qty_keys:,} 键 / {iom_q:,.4f}", f"{fms_q:,.4f}",
      ("全部一致，无单边/无数量差" if (qty_diff_keys==0 and iom_only==0 and fms_only==0) else
       f"数量差键 {qty_diff_keys}，仅IOM {iom_only}，仅FMS {fms_only}")],
     ["Q01–Q20 成本(301等)","17个金额分组，兴平/工厂", f"{cost_iom:,.2f}", f"{cost_fms:,.2f}",
      ("逐键按分一致" if cost_both_equal==0 else f"{cost_both_equal} 键等量但金额差超分") + f"；差额 {cost_fms-cost_iom:,.4f}"],
     ["IMC 计价↔FMS",f"区{district}/组织2/计价月{month}", f"按分一致 {imc_ok}，双方零金额 {imc_zero}",
      f"差异超分 {imc_diff}，待确认桶 {imc_pending}",
      "无超分差异" if imc_diff==0 else "存在超分差异，见IMC页"],
    ]
    for r in overview: ws.append(r)
    for b in bsum:
        ws.append([f"{b['rule']} 库存勾稽", b.get('scope',''), b.get('out',''), b.get('received',''),
                   f"差异键 {b.get('differences','0')}；拒收 {b.get('rejected','0')}，货损 {b.get('damage','0')}"])
    ws.append([])
    ws.append(["结论", "见下，逐项按附件口径核对；差异项已列「差异明细」。"])
    style(ws, [22, 34, 40, 30, 46])
    for row in ws.iter_rows(min_row=1):
        for c in row: c.alignment = Alignment(wrap_text=True, vertical="top")

    # ---------- 编号与来源 ----------
    ws = wb.create_sheet("编号与来源")
    ws.append(["编号","日志分组","名称","数量口径","金额范围","备注短码/类型"])
    Q_COMMENT = {"705":"备注51-","728":"备注61-","707":"备注56-","706":"备注60-","724":"其他且备注07- 或盘亏出库",
     "719":"备注59-","723":"其他且备注03- 或盘盈入库","704":"原因22/23 库存调整","714":"原因22/23 库存调整",
     "743":"跨仓调拨出库","741":"跨仓调拨入库","745":"调拨拒收","746":"调拨货损","715":"返修入库"}
    for r in qs:
        g = r["group"]
        ws.append([r["rule"], g, NAMES.get(g,""), QTY.get(g,""), "金额" if g in AMOUNT_GROUPS else "仅数量",
                   Q_COMMENT.get(g,"")])
    style(ws, [8, 10, 22, 18, 10, 26])

    # ---------- 数量核对 ----------
    ws = wb.create_sheet("数量核对")
    ws.append(["规则","分组","名称","数量键","双方有","仅IOM","仅FMS","数量差异键","IOM数量","FMS数量","差额(FMS-IOM)"])
    for r in qs:
        ws.append([r["rule"], r["group"], r["name"], r.get("quantity_keys"), r.get("both_keys"), r.get("iom_only_keys"),
                   r.get("fms_only_keys"), r.get("quantity_diff_keys"), num(r.get("iom_quantity")), num(r.get("fms_quantity")),
                   num(r.get("fms_quantity"))-num(r.get("iom_quantity"))])
    style(ws, [8,8,22,10,9,9,9,11,18,18,18])

    # ---------- 成本核对 ----------
    ws = wb.create_sheet("成本核对")
    ws.append(["规则","分组","名称","成本键(IOM)","成本键(FMS)","双方有","IOM金额(301)","FMS金额","差额(FMS-IOM)","等量金额差>分键"])
    for r in qs:
        if r["group"] not in AMOUNT_GROUPS: continue
        ws.append([r["rule"], r["group"], r["name"], r.get("cost_iom_keys"), r.get("cost_fms_keys"), r.get("cost_both_keys"),
                   num(r.get("cost_iom_amount")), num(r.get("cost_fms_amount")),
                   num(r.get("cost_fms_amount"))-num(r.get("cost_iom_amount")), r.get("cost_both_equal_qty_diff_cent_keys")])
    style(ws, [8,8,22,12,12,9,20,20,18,16])

    # ---------- IMC成本核对 ----------
    ws = wb.create_sheet("IMC成本核对")
    ws.append(["规则","分组","名称","按分一致键","双方零金额","可比FMS金额","可比IMC金额","IMC-FMS","待确认FMS金额","IMC桶混入/跨组"])
    for r in imc:
        ws.append([r["rule"], r["group"], r["name"], r.get("金额按分一致"), r.get("双方零金额"),
                   num(r.get("可比FMS金额")), num(r.get("可比IMC金额")), num(r.get("可比IMC减FMS")),
                   num(r.get("待确认FMS金额")), r.get("IMC桶有其他来源或跨组")])
    style(ws, [8,8,22,12,11,18,18,14,16,14])

    # ---------- 差异明细 ----------
    ws = wb.create_sheet("差异明细")
    ws.append(["规则","分组","类别","库存单号","仓库","货主","物料","单位","IOM数量","FMS数量","数量差(FMS-IOM)",
               "IOM金额","FMS金额","金额差(FMS-IOM)","来源类型","来源原因"])
    for r in diffs:
        ws.append([r["rule"], r["group"], r["category"], r["business_code"], r["warehouse"], r["owner"],
                   r["goods_code"], r["unit"], num(r.get("iom_quantity")), num(r.get("fms_quantity")),
                   num(r.get("quantity_difference_fms_minus_iom")), num(r.get("iom_amount")), num(r.get("fms_amount")),
                   num(r.get("amount_difference_fms_minus_iom")), r.get("source_types",""), r.get("source_reasons","")])
    style(ws, [7,7,14,26,11,10,24,8,14,14,14,16,16,16,14,12])

    # ---------- 业务勾稽 ----------
    ws = wb.create_sheet("业务勾稽")
    ws.append(["规则","范围","源单数","核对键","出库量","正常入库量","拒收量","货损量","期初在途","期末在途","差异键"])
    for b in bsum:
        ws.append([b["rule"], b["scope"], b["source_orders"], b["keys"], num(b["out"]), num(b["received"]),
                   num(b.get("rejected","0")), num(b.get("damage","0")), num(b.get("opening_transit","0")),
                   num(b.get("closing_transit","0")), b.get("differences","0")])
    style(ws, [8,26,11,11,18,18,14,14,14,14,10])

    return wb
