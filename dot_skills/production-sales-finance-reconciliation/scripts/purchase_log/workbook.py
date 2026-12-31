from collections import Counter

import deliverables
from reporting import display, status as report_status

from purchase_log.common import add_sheet, month_bounds
from purchase_log import receipts
from purchase_log.receipts import (
    BRIDGE_COLUMNS, DETAIL_COLUMNS, RULE_COLUMNS, SCOPE_COLUMNS,
    SUPPLIER_COLUMNS, TAX_NOTE,
)


def _stage(rows, rule, stage):
    for row in rows:
        if row.get("rule") == rule and row.get("stage") == stage:
            return row
    return None


def _state(comparable, diff=False, missing=False, pending=False):
    return report_status(comparable, 1 if diff else 0, 1 if pending else 0, 1 if missing else 0)


def add_report_rows(report, recon, month):
    summaries = recon["rule_summary"]
    scope_total = len(recon["scope_exclusions"])
    scope_sheet = f"货主范围差{scope_total}行"
    for group in (601, 602):
        rule = f"CG0{group - 600}"
        srm = _stage(summaries, rule, "SRM 审核") or {}
        iom = _stage(summaries, rule, "IOM 出入库") or {}
        fms = _stage(summaries, rule, "FMS 工厂采购业务") or {}
        matched = _stage(summaries, rule, "IOM 匹配 FMS") or {}
        excluded = _stage(summaries, rule, "IOM 范围差")
        wms = _stage(summaries, rule, "WMS 财审")
        action = "采购入库" if group == 601 else "采购退货"
        all_lines = (srm.get("lines", 0) or 0) + (iom.get("lines", 0) or 0) + (fms.get("lines", 0) or 0)
        if not all_lines:
            report.add(
                f"{rule} {action}收退", "无可比记录", "SRM 审核 / IOM 出入库 / FMS 工厂采购业务",
                note="提取目录中无该组收退记录。", detail="采购收退规则汇总",
            )
            continue
        left, right = srm.get("qty"), iom.get("qty")
        delta = (left or 0) - (right or 0) if left is not None and right is not None else None
        missing = not srm.get("lines") or not iom.get("lines")
        state = _state(1, bool(delta), missing)
        report.add(
            f"{rule} {action}数量（SRM / IOM）", state, "SRM 审核 / IOM 出入库",
            left, right, delta,
            f"{srm.get('docs', 0)} 张 SRM 源单、{srm.get('lines', 0)} 行；"
            f"{iom.get('docs', 0)} 张 IOM 源单、{iom.get('lines', 0)} 行；"
            f"口径：{srm.get('note', '').split('。')[0]}。",
            "采购收退规则汇总",
        )
        left, right = matched.get("qty"), fms.get("qty")
        delta = (left or 0) - (right or 0) if left is not None and right is not None else None
        state = _state(1, bool(delta), not matched.get("lines") or not fms.get("lines"))
        report.add(
            f"{rule} {action}数量（IOM 匹配 / FMS）", state, "IOM 匹配 FMS / FMS 工厂采购业务",
            left, right, delta,
            f"工厂口径交集 {matched.get('docs', 0)} 张源单、{matched.get('lines', 0)} 行；"
            f"FMS {fms.get('docs', 0)} 张源单、{fms.get('lines', 0)} 行。",
            "采购收退规则汇总",
        )
        left, right = srm.get("gross"), iom.get("gross")
        delta = (left or 0) - (right or 0) if left is not None and right is not None else None
        price_diff_rows = sum(
            1 for row in recon["exceptions"]
            if row.get("rule") == rule and row.get("category") == "采购与库存含税价差"
        )
        state = _state(1, bool(delta) and abs(delta) > receipts.CENT, not srm.get("lines") or not iom.get("lines"))
        report.add(
            f"{rule} {action}含税金额（SRM / IOM）", state, "SRM 审核 / IOM 出入库",
            left, right, delta,
            f"含税金额差 {display(delta)}；价差明细 {price_diff_rows} 行。",
            "采购收退差异明细" if state == "有差异" else "采购收退规则汇总",
        )
        left, right = matched.get("net_iom_cost"), fms.get("net_fms")
        delta = (left or 0) - (right or 0) if left is not None and right is not None else None
        state = _state(1, bool(delta) and abs(delta) > receipts.CENT,
                       not matched.get("lines") or not fms.get("lines"))
        report.add(
            f"{rule} 采购收退未税成本复算", state, "IOM 匹配 FMS 成本复算 / FMS 未税金额",
            left, right, delta, "按库存成本单价乘数量复算 IOM 未税成本，与 FMS 未税金额比较。",
            "采购收退差异明细" if state == "有差异" else "采购收退规则汇总",
        )
        left, right = fms.get("net_fms"), matched.get("net_master_tax")
        delta = (left or 0) - (right or 0) if left is not None and right is not None else None
        state = _state(1, bool(delta) and abs(delta) >= 1,
                       not matched.get("lines"))
        report.add(
            f"{rule} 供应商档案税率试算", state, "FMS 未税 / IOM 含税按档案税率试算",
            left, right, delta,
            f"按现行供应商档案税率试算，差 {display(delta)} 元；低于 1 元阈值仅提示。",
            "采购收退差异明细" if state == "有差异" else "采购收退规则汇总",
        )
        if group == 601 and wms is not None:
            if not recon.get("wms_available") or not wms.get("lines"):
                report.add(
                    "CG01 WMS 财审取证", "缺数据", "WMS 财审 / SRM 审核",
                    note=wms.get("note", "未取 WMS 财审数据。"), detail="采购收退规则汇总",
                )
        if excluded:
            scope_rows = [row for row in recon["scope_exclusions"] if row.get("rule") == rule]
            report.add(
                f"{rule} 货主范围差", "待核", "绑定自营仓非耗材货主 / FMS 工厂采购范围",
                excluded.get("qty"), None, None,
                f"{excluded.get('lines', 0)} 行、{excluded.get('docs', 0)} 张源单，"
                f"数量 {display(excluded.get('qty'))}、含税 {display(excluded.get('gross'))} 单列；"
                "绑定自营仓非耗材货主未进入 FMS 工厂采购，不影响同口径核对。",
                scope_sheet,
            )


def narrative_sections(recon, outsource_result=None, outsource_available=True):
    month = recon["month"]
    checks = recon["checks"]
    lines = [
        f"- 仓库范围：{'、'.join(recon['warehouses'])}（{len(recon['warehouses'])} 仓外部供应商）。",
        f"- 规则口径：CG01 原材料采购收货；CG02 采购退货；IOM 匹配 FMS 后按未税成本与档案税率试算。",
    ]
    for stats in checks:
        rule = stats["rule"]
        exceptions = stats.get("exceptions") or {}
        exception_text = "；".join(f"{key} {value} 行" for key, value in exceptions.items()) or "无"
        lines.append(
            f"- {rule}：SRM/IOM 对照键 {stats['srm_sku_unit_source_keys']} 个，IOM/FMS 公共键 "
            f"{stats['iom_fms_common_keys']} 个，范围差 {stats['iom_excluded_lines']} 行"
            f"（{stats['iom_excluded_docs']} 张源单）；异常分类：{exception_text}；"
            f"档案税率 {', '.join(stats.get('tax_master_rates') or []) or '—'}；"
            f"当月原始 SRM {stats['full_raw_srm_month_lines']} 行、IOM {stats['full_raw_iom_month_lines']} 行"
            + (f"；WMS 财审 {stats['wms_docs']} 张、{stats['wms_lines']} 行"
               if stats.get("wms_docs") is not None else "")
            + "。"
        )
    scope = recon["scope_exclusions"]
    if scope:
        lines.append(
            f"- 货主范围差 {len(scope)} 行："
            + "；".join(
                f"{rule} {count} 行（{qty} 数量）"
                for rule, count, qty in (
                    (rule, sum(1 for row in scope if row.get("rule") == rule),
                     display(sum((row.get("qty") or 0 for row in scope if row.get("rule") == rule),
                                 receipts.ZERO)))
                    for rule in sorted({row.get("rule") for row in scope})
                )
            )
            + "。"
        )
    receipt_details = []
    for row in recon["rule_summary"]:
        if row.get("stage") in ("IOM 范围差", "WMS 财审"):
            continue
        receipt_details.append(
            f"- {row['rule']} {row['stage']}：{row['docs']} 张源单、{row['lines']} 行、"
            f"{row['suppliers']} 家供应商，数量 {display(row['qty'])}，含税 {display(row['gross'])}，"
            f"档案税率试算未税 {display(row['net_master_tax'])}"
            + (f"，IOM 成本未税 {display(row['net_iom_cost'])}" if row.get("net_iom_cost") is not None else "")
            + (f"，FMS 未税 {display(row['net_fms'])}" if row.get("net_fms") is not None else "")
            + "。"
        )
    sections = [
        ("采购收退核对摘要", lines),
        ("各阶段汇总", receipt_details),
    ]
    outsource_lines = []
    if outsource_result:
        verification = outsource_result["verification"]
        outsource_lines.extend([
            f"- CG03/CG04/CG05 委外往来：{verification['docs']} 张源单、{verification['groups']} 个分组、"
            f"财务 {verification['finance_rows']} 行、IOM {verification['iom_rows']} 行、FMS {verification['fms_rows']} 行。",
            f"- 数量：财务 {display(verification['finance_qty'])}，IOM {display(verification['iom_actual_qty'])}，"
            f"FMS {display(verification['fms_qty'])}；含税含运 808 差 {display(verification['fms_minus_finance_808'])}，"
            f"未税含运 807 差 {display(verification['fms_minus_finance_807'])}；未计价 {verification['unpriced_rows']} 行。",
        ])
        for row in outsource_result["summary"]:
            outsource_lines.append(
                f"- {row['rule']} {row['name']}：{row['status']}；差异分组 {row['difference_groups']} 组；{row.get('note', '')}"
            )
        if outsource_result.get("issues"):
            first = outsource_result["issues"][0]
            outsource_lines.append(
                f"- 委外桥接校验发现 {len(outsource_result['issues'])} 项问题，首项：{first['kind']}。"
            )
    else:
        outsource_lines.append("- 未提供委外取数目录，CG03/CG04/CG05 委外往来规则未执行。")
    sections.append(("委外往来（CG03/CG04/CG05）", outsource_lines))
    sections.append(("口径与限制", [
        f"- 税率口径：{TAX_NOTE}。",
        "- 仓库范围按取数清单确定；IOM 范围差将绑定自营仓非耗材货主单列，不混入工厂采购交集。",
        "- 跨期记录保留在取数中，按审核/账务日期区间筛选当月并标记。",
        "- 全程只读，结果由内置脚本基于取数文件生成。",
    ]))
    return sections


def build_workbook(month, recon, outsource_result, report, stamp):
    import reconcile_outsourcing

    book = deliverables.workbook()
    checks = recon["checks"]
    raw_lines = sum(stats["full_raw_srm_month_lines"] + stats["full_raw_iom_month_lines"] for stats in checks)
    outsource_note = (
        f"委外往来分组 {len(outsource_result['rows'])} 个。"
        if outsource_result else "未提供委外取数，委外规则未执行。"
    )
    extra = [
        ("批次信息", [
            f"账期：{month}；仓库：{'、'.join(recon['warehouses'])}（{len(recon['warehouses'])} 仓外部供应商）。",
            f"规则：CG01 采购收货、CG02 采购退货、CG03/CG04/CG05 委外往来；"
            f"当月原始 SRM/IOM 行 {raw_lines} 行；货主范围差 {len(recon['scope_exclusions'])} 行。",
            "WMS 财审与 SRM 对应 " + str(len(recon["wms_srm_bridge"])) + " 行；" + outsource_note,
        ]),
        ("口径说明", [
            "采购收退按 SRM 审核、IOM 库存收退、FMS 工厂采购三段核对；未税按供应商档案税率试算并与 IOM 成本复算交叉验证。",
            "绑定自营仓非耗材货主单独列入货主范围差，不计入工厂采购交集。",
            "委外往来复用统一委外核对引擎，汇总与差异页签数据驱动。",
        ]),
    ]
    deliverables.overview(book, report, extra=extra)
    add_sheet(book, "采购收退规则汇总", recon["rule_summary"], RULE_COLUMNS)
    add_sheet(book, "采购收退差异明细", recon["exceptions"], DETAIL_COLUMNS)
    add_sheet(book, f"货主范围差{len(recon['scope_exclusions'])}行",
              recon["scope_exclusions"], SCOPE_COLUMNS)
    if outsource_result:
        summary_rows = [
            {key: row.get(key, "") for key in reconcile_outsourcing.PURCHASE_SUMMARY_COLUMNS}
            for row in outsource_result["summary"]
        ]
        outsource_rows = outsource_result["rows"]
        outsource_diffs = outsource_result["differences"]
    else:
        summary_rows, outsource_rows, outsource_diffs = [], [], []
    add_sheet(book, "委外规则汇总", summary_rows,
              reconcile_outsourcing.PURCHASE_SUMMARY_COLUMNS, status_col="status")
    add_sheet(book, "委外源单明细", outsource_rows, reconcile_outsourcing.DETAIL_COLUMNS)
    add_sheet(book, "委外差异", outsource_diffs, reconcile_outsourcing.DETAIL_COLUMNS)
    add_sheet(book, "WMS财审与SRM对应", recon["wms_srm_bridge"], BRIDGE_COLUMNS)
    add_sheet(book, "分供应商汇总", recon["supplier_summary"], SUPPLIER_COLUMNS)
    return book
