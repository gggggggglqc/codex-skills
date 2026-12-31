import argparse
from pathlib import Path

import deliverables
import reconcile_outsourcing
from reporting import Report
from trade_extract import validate_month

from purchase_log import receipts
from purchase_log import workbook as receipt_workbook
from purchase_log.common import (
    extract_timestamp, max_timestamp, month_bounds, write_csv, write_json,
)

TIMESTAMP_FIELDS = (
    "audit_time", "billing_time", "arrived_time", "business_date", "update_time",
    "head_update", "line_update", "confirm_time", "receive_time",
    "financial_audit_time", "arrive_time", "finish_time", "create_time",
    "detail_created", "detail_updated", "head_created", "calc_success_time",
    "bridge_created", "bridge_updated", "order_billing_time",
)


def write_receipt_outputs(directory, recon):
    directory = Path(directory)
    write_csv(directory, "rule_summary.csv", recon["rule_summary"], receipts.RULE_COLUMNS)
    write_csv(directory, "line_reconciliation.csv", recon["line_reconciliation"], receipts.DETAIL_COLUMNS)
    write_csv(directory, "exceptions.csv", recon["exceptions"], receipts.DETAIL_COLUMNS)
    write_csv(directory, "supplier_summary.csv", recon["supplier_summary"], receipts.SUPPLIER_COLUMNS)
    write_csv(directory, "wms_srm_bridge.csv", recon["wms_srm_bridge"], receipts.BRIDGE_COLUMNS)
    write_csv(directory, "scope_exclusions.csv", recon["scope_exclusions"], receipts.SCOPE_COLUMNS)
    write_json(directory, "rule_summary.json", {
        "summary": recon["rule_summary"],
        "checks": recon["checks"],
    })
    return directory


def _find_outsource_dir(extract_dir, explicit):
    candidates = [explicit] if explicit else [extract_dir, extract_dir / "purchase_outsource"]
    for candidate in candidates:
        if not candidate:
            continue
        if ((candidate / "outsourcing_finance.json.gz").exists()
                or (candidate / "finance.csv").exists()):
            return candidate
    return None


def _data_timestamp(data, outsource_result, outsource_dir):
    rows = []
    for group in data["groups"].values():
        rows.extend(group["srm"])
        rows.extend(group["iom"])
        rows.extend(group["fms"])
    rows.extend(data.get("wms") or [])
    rows.extend(data.get("delivery_plan") or [])
    if outsource_result:
        raw = outsource_result.get("raw") or {}
        for name in ("finance", "iom", "fms", "bridge"):
            rows.extend(raw.get(name) or [])
    return max_timestamp(rows, TIMESTAMP_FIELDS)


def main(argv=None):
    parser = argparse.ArgumentParser(description="核对采购日志 CG01–CG04 收退与委外往来并生成可复现交付物")
    parser.add_argument("--month", required=True, help="核对月份 YYYY-MM")
    parser.add_argument("--extract-dir", required=True, type=Path, help="extract_purchase_log.py 输出目录")
    parser.add_argument("--out", required=True, type=Path, help="输出目录")
    parser.add_argument("--stamp", help="输出日期戳 YYYYMMDD，默认取 extracted_at 或数据时间")
    parser.add_argument("--warehouse", action="append", help="可选，覆盖 warehouse_scope 的仓库范围")
    parser.add_argument("--outsourcing-extract-dir", type=Path,
                        help="可选，委外取数目录；默认在取数目录或其 purchase_outsource 子目录查找")
    args = parser.parse_args(argv)
    validate_month(parser, args.month)
    if not args.extract_dir.exists():
        parser.error(f"取数目录不存在：{args.extract_dir}")
    data = receipts.load(args.extract_dir)
    if not any(data["groups"][group]["srm"] or data["groups"][group]["iom"]
               or data["groups"][group]["fms"] for group in (601, 602)):
        parser.error("取数目录缺少 601/602 的 SRM/IOM/FMS 数据")
    if args.outsourcing_extract_dir and not args.outsourcing_extract_dir.exists():
        parser.error(f"委外取数目录不存在：{args.outsourcing_extract_dir}")
    outsource_dir = _find_outsource_dir(args.extract_dir, args.outsourcing_extract_dir)
    outsource_result = None
    if outsource_dir:
        outsource_data = reconcile_outsourcing.load_extracts(outsource_dir, fee_only=False)
        if outsource_data["finance"] or outsource_data["fms"]:
            outsource_result = reconcile_outsourcing.reconcile(
                args.month, data=outsource_data, fee_only=False,
            )

    recon = receipts.reconcile(data, args.month, args.warehouse)
    timestamp = extract_timestamp(args.extract_dir)
    if not timestamp and outsource_dir:
        timestamp = extract_timestamp(outsource_dir)
    if not timestamp:
        timestamp = _data_timestamp(data, outsource_result, outsource_dir)
    stamp = deliverables.date_stamp(timestamp, args.stamp)
    if outsource_result:
        outsource_result["stamp"] = stamp
        outsource_result["verification"]["stamp"] = stamp
        outsource_result["verification"]["extracted_at"] = timestamp or ""

    write_receipt_outputs(args.out / "purchase_receipt_return", recon)
    if outsource_result:
        reconcile_outsourcing.write_outputs(args.out / "purchase_outsource", outsource_result, variant="purchase")

    checks = recon["checks"]
    total_srm = sum(stats["full_raw_srm_month_lines"] for stats in checks)
    total_iom = sum(stats["full_raw_iom_month_lines"] for stats in checks)
    wms_lines = sum((stats.get("wms_lines") or 0) for stats in checks)
    month_start, month_end = month_bounds(args.month)
    title = f"{deliverables.month_label(args.month)} 产销核算采购日志核对（CG01–CG04）"
    scope = (
        f"{args.month}（{month_start} 至 {month_end}，不含结束日）；"
        f"{len(recon['warehouses'])} 仓外部供应商；"
        f"当月原始 SRM {total_srm} 行、IOM {total_iom} 行、WMS {wms_lines} 行；"
        + (f"委外往来分组 {len(outsource_result['rows'])} 个。" if outsource_result else "未提供委外取数，CG03/CG04/CG05 未执行。")
    )
    report = Report(title, scope)
    receipt_workbook.add_report_rows(report, recon, args.month)
    if outsource_result:
        reconcile_outsourcing.add_report_rows(
            report, outsource_result,
            detail_sheets={"差异与未计价明细": "委外差异", "分组明细": "委外源单明细"},
        )
    else:
        report.add(
            "CG03/CG04/CG05 委外往来", "未执行", "委外取数 / 采购收退",
            note="未提供委外取数目录，CG03/CG04/CG05 委外往来规则未执行。",
            detail="委外源单明细",
        )

    book = receipt_workbook.build_workbook(args.month, recon, outsource_result, report, stamp)
    path = args.out / deliverables.standard_xlsx(args.month, "采购日志核对", stamp)
    from purchase_log.common import save_workbook
    save_workbook(book, path, stamp)

    meta = [
        ("账期", f"{deliverables.month_label(args.month)}（{month_start} 至 {month_end}，不含结束日）"),
        ("取数时点", timestamp or stamp),
        ("仓库范围", "、".join(recon["warehouses"])),
        ("规则", "CG01/CG02 原材料采购收退；CG03/CG04/CG05 外部委外往来"),
        ("范围", f"当月原始 SRM {total_srm} 行、IOM {total_iom} 行、WMS {wms_lines} 行；"
                 f"收退明细 {len(recon['line_reconciliation'])} 行、异常 {len(recon['exceptions'])} 行、"
                 f"货主范围差 {len(recon['scope_exclusions'])} 行。"),
    ]
    sections = receipt_workbook.narrative_sections(
        recon, outsource_result=outsource_result, outsource_available=outsource_result is not None,
    )
    notes = [
        "本报告由技能内置脚本按取数文件自动生成，同数据同结果。",
        "全程只读，未连接数据库、未修改业务数据。",
        "WMS 财审以相同票据范围的 SRM 子单计价；WMS 未取数时单独标记待取证。",
    ]
    reply_extra = (
        f"范围：{len(recon['warehouses'])} 个仓库；SRM {total_srm} 行、IOM {total_iom} 行、"
        f"WMS {wms_lines} 行；货主范围差 {len(recon['scope_exclusions'])} 行"
        + (f"；委外分组 {len(outsource_result['rows'])} 个。" if outsource_result else "；委外未执行。")
    )
    deliverables.write_deliverables(
        args.out, args.month, "采购日志核对", report, stamp=stamp,
        meta=meta, sections=sections, notes=notes, reply_extra=reply_extra,
    )
    print(path)
    print(report.headline())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
