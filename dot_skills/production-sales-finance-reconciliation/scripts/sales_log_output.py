"""Deterministic workbook, narrative and DingTalk reply for sales-log checks."""
import csv
import json
from decimal import Decimal
from pathlib import Path

import deliverables
from reporting import Report, decimal, display, status
from trade_extract import month_bounds

SUBJECT = '销售日志核对'
REPLY_SUBJECT = '销售日志'
RULE_TITLES = {"S01": "发出商品", "S02": "已收货", "S03": "拒收", "S04": "退货", "S05": "采购货损"}
QTY_FMT = '#,##0.######'
SUB_HEADERS = ["rule", "check", "fms_rows", "business_rows", "fms_docs", "business_docs",
               "fms_qty", "business_qty", "fms_minus_business", "matched_keys",
               "fms_only_keys", "business_only_keys", "quantity_diff_keys", "status"]
DIFF_FIELDS = ["rule", "check", "state", "grp", "doc", "line", "event_date", "factory", "out_wh",
               "in_wh", "wh", "owner", "material", "unit", "fms_qty", "business_qty",
               "fms_minus_business", "fms_lines", "business_lines", "fms_ids", "business_ids"]
ROLLUP_FIELDS = ["rule", "dimension", "code", "fms_rows", "business_rows", "fms_qty",
                 "business_qty", "fms_minus_business"]
EXCLUDED_FIELDS = ["doc", "line", "event_date", "billing_time", "external_order_id", "in_wh",
                   "owner", "material", "good_actual", "bad_actual", "status", "reason", "qty"]
UNIT_FIELDS = ["rule", "unit", "rows"]


def _read_csv(path):
    if not path.is_file():
        return [], []
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or []), list(reader)


def _number(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float, Decimal)):
        return decimal(value)
    try:
        return decimal(value)
    except Exception:
        return value


def _int(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(Decimal(str(value)))
        except Exception:
            return value


def _fmt(value):
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {_fmt(v)}" for k, v in sorted(value.items(), key=lambda x: str(x[0]))) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_fmt(v) for v in value) + "]"
    if isinstance(value, str):
        number = _number(value)
        return display(number) if isinstance(number, Decimal) else value
    if isinstance(value, Decimal):
        return display(value)
    return display(value) if value is not None else "—"


def _stamp_value(out_dir, results):
    for key in ("queried_at", "generated_at", "extract_time", "数据时间戳", "取数时间", "timestamp"):
        if results.get(key):
            return results[key]
    log = out_dir / "extract_log.json"
    if log.is_file():
        try:
            data = json.loads(log.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            data = {}
        if isinstance(data, dict) and data:
            return sorted(data)[-1]
    return None


def build_report(month, checks, diffs):
    report = Report(f"{month} 销售日志数量核对",
                    "主核对按源单和明细匹配，页面汇总与归期复核另列。不同单位的数量合计仅作勾稽。")
    for r in sorted(checks, key=lambda x: x.get("check") != "主核对"):
        rule, label = r.get("rule", ""), r.get("check", "")
        basis = {
            "主核对": "FMS / MES" if rule in ("S01", "S02") else "FMS / IOM 实收",
            "日志来源详情对页面子单汇总": "FMS 明细 / 页面汇总",
            "IOM 实际正残合计对 MES 页面": "IOM 实收 / MES 页面",
            "FMS 对 IOM 到货量": "FMS / IOM 到货量",
            "理由55到货归期校验": "FMS / 到货日数量",
        }.get(label, label)
        first = next((d for d in diffs if (d.get("rule"), d.get("check")) == (rule, label)), None)
        one_sided = int(r.get("fms_only_keys") or 0) + int(r.get("business_only_keys") or 0)
        bad = int(r.get("quantity_diff_keys") or 0)
        missing = int(r.get("missing_key_count") or 0) + int(r.get("missing_qty_keys") or 0)
        repeat = r.get("status") == "明细键重复待核"
        state = status(int(r.get("matched_keys") or 0), bad, one_sided or repeat, missing)
        note = f"数量相符 {int(r.get('matched_keys') or 0):,} 组"
        if bad or one_sided:
            note += (f"，数量差 {bad} 组，左独有 {int(r.get('fms_only_keys') or 0)} 组，"
                     f"右独有 {int(r.get('business_only_keys') or 0)} 组")
        if missing:
            note += f"，关键值缺失 {missing} 组"
        if repeat:
            note += "。需排查来源行重复"
        if first:
            anchor = first.get("doc") or first.get("material") or "缺失的来源单号"
            note += "。先查 " + str(anchor)
        a, b = (decimal(r.get(k + "_qty")) if int(r.get(k + "_rows") or 0) else None
                for k in ("fms", "business"))
        delta = decimal(r.get("fms_minus_business")) if r.get("fms_minus_business") not in (None, "") else None
        report.add(rule + " " + RULE_TITLES.get(rule, "") + (" · 主核" if label == "主核对" else " · 复核"),
                   state, basis, a, b, delta, note, "differences.csv" if first else "results.csv")
    report.add("交易金额、成本及凭证", "未执行", note="本次仅核数量，金额及凭证需分别对账。")
    return report


def _rows_for(records, headers, numeric_columns=None, integer_columns=None):
    numeric_columns = set(numeric_columns or ())
    integer_columns = set(integer_columns or ())
    rows = []
    for record in records:
        row = []
        for header in headers:
            value = record.get(header)
            if header in integer_columns:
                value = _int(value)
            elif header in numeric_columns:
                value = _number(value)
            row.append("" if value is None else value)
        rows.append(row)
    return rows


def _formats(headers, numeric_columns, integer_columns, money_columns=()):
    formats = {}
    for index, header in enumerate(headers, 1):
        if header in integer_columns:
            formats[index] = deliverables.INTEGER
        elif header in money_columns:
            formats[index] = deliverables.MONEY
        elif header in numeric_columns:
            formats[index] = QTY_FMT
    return formats


def _main_lines(checks):
    main = sorted((r for r in checks if r.get("check") == "主核对"), key=lambda x: str(x.get("rule")))
    lines = []
    for r in main:
        rule = r.get("rule", "")
        title = RULE_TITLES.get(rule, "")
        left = _number(r.get("fms_qty"))
        right = _number(r.get("business_qty"))
        delta = _number(r.get("fms_minus_business"))
        lines.append(
            f"{rule} {title}：FMS {_fmt(left)} / 业务 {_fmt(right)}，差额 {_fmt(delta)}，"
            f"状态 {r.get('status') or '—'}（可比组 {r.get('matched_keys') or 0}，"
            f"差异键 {r.get('quantity_diff_keys') or 0}，左独有 {r.get('fms_only_keys') or 0}，"
            f"右独有 {r.get('business_only_keys') or 0}）。")
    if not lines:
        lines.append("未找到主核对记录。")
    return lines


def _context_lines(context):
    lines = []
    for key in sorted(context or {}):
        lines.append(f"{key}：{_fmt(context[key])}")
    if not lines:
        lines.append("未提供取数上下文。")
    return lines


def _row_qty(row):
    if row.get("qty") not in (None, ""):
        return _number(row.get("qty"))
    parts = [_number(row.get(k)) for k in ("good_actual", "bad_actual") if row.get(k) not in (None, "")]
    parts = [p for p in parts if isinstance(p, Decimal)]
    return sum(parts, Decimal(0)) if parts else None


def _s05_lines(checks, context, excluded_rows):
    lines = []
    s05 = next((r for r in checks if r.get("rule") == "S05" and r.get("check") == "主核对"), None)
    if s05:
        lines.append(
            f"S05 主核对：FMS {_fmt(_number(s05.get('fms_qty')))} / 业务 {_fmt(_number(s05.get('business_qty')))}，"
            f"差额 {_fmt(_number(s05.get('fms_minus_business')))}，状态 {s05.get('status') or '—'}。")
    s05_context = (context or {}).get("S05")
    if isinstance(s05_context, dict):
        for key in sorted(s05_context):
            lines.append(f"{key}：{_fmt(s05_context[key])}")
    if excluded_rows:
        quantities = [q for q in (_row_qty(row) for row in excluded_rows) if isinstance(q, Decimal)]
        total = sum(quantities, Decimal(0)) if quantities else None
        lines.append(f"理由56排除明细 {len(excluded_rows)} 条，数量合计 {_fmt(total)}。")
    else:
        lines.append("未提取到理由56排除明细。")
    return lines


def _checks_table_lines(checks, diffs):
    lines = ["| rule | check | FMS行 | 业务行 | FMS单 | 业务单 | FMS数量 | 业务数量 | 差额 | 对比状态 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for r in checks:
        lines.append("| " + " | ".join(display(_number(r.get(k)) if k.endswith("_qty") or k == "fms_minus_business"
                                               else r.get(k)) for k in
                                      ("rule", "check", "fms_rows", "business_rows", "fms_docs", "business_docs",
                                       "fms_qty", "business_qty", "fms_minus_business", "status")) + " |")
    if not checks:
        lines.append("| — | 无子核对记录 | — | — | — | — | — | — | — | — |")
    return lines


def _rules_section(checks, diffs):
    lines = []
    rules = sorted({str(r.get("rule")) for r in checks if r.get("rule")})
    for rule in rules:
        group = [r for r in checks if str(r.get("rule")) == rule]
        main = next((r for r in group if r.get("check") == "主核对"), None)
        if not main:
            continue
        left = _number(main.get("fms_qty"))
        right = _number(main.get("business_qty"))
        delta = _number(main.get("fms_minus_business"))
        lines.append(f"- {rule} {RULE_TITLES.get(rule, '')}：主核对 FMS {_fmt(left)} / 业务 {_fmt(right)}，"
                     f"差额 {_fmt(delta)}，状态 {main.get('status') or '—'}；"
                     f"子核对 {len(group)} 项，差异键 {main.get('quantity_diff_keys') or 0} 个，"
                     f"单边键 {int(main.get('fms_only_keys') or 0) + int(main.get('business_only_keys') or 0)} 个。")
    if not lines:
        lines.append("- 无主核对记录。")
    return lines


def _build_workbook(report, month, checks, context, headers, sheets_data):
    book = deliverables.workbook()
    extra = [
        ("范围与数据", [
            f"账期：{month}（自然月 {sheets_data['start']} 至 {sheets_data['end']}，不含结束日）。",
            "数据源：fms_cost / erp_iom / mes_order（只读）；按数量维度核对 S01–S05。",
            f"数据时间：{sheets_data['stamp_value'] or '—'}；报告批次：{sheets_data['stamp']}。",
        ]),
        ("S01–S05 主核对汇总", _main_lines(checks)),
        ("取数上下文", _context_lines(context)),
        ("S05 排除与口径", _s05_lines(checks, context, sheets_data["excluded"])),
    ]
    deliverables.overview(book, report, extra=extra)

    integer_columns = {"fms_rows", "business_rows", "fms_docs", "business_docs", "matched_keys",
                       "fms_only_keys", "business_only_keys", "quantity_diff_keys",
                       "fms_lines", "business_lines", "rows"}
    numeric_columns = {"fms_qty", "business_qty", "fms_minus_business", "good_actual", "bad_actual",
                       "qty"}
    sub_headers = SUB_HEADERS
    sub_rows = _rows_for(checks, sub_headers, numeric_columns, integer_columns)
    deliverables.sheet(book, "S01-S05子核对明细", sub_headers, sub_rows,
                       title=f"S01–S05 子核对明细（{len(checks)} 项）",
                       formats=_formats(sub_headers, numeric_columns, integer_columns),
                       status_col=14)

    diff_headers, diff_rows = sheets_data["diffs"]
    diff_headers = diff_headers or DIFF_FIELDS
    page = deliverables.sheet(book, "差异明细", diff_headers,
                              _rows_for(diff_rows, diff_headers, numeric_columns, integer_columns),
                              title=f"差异明细（{len(diff_rows)} 行）",
                              formats=_formats(diff_headers, numeric_columns, integer_columns),
                              status_col=(diff_headers.index("state") + 1 if "state" in diff_headers else None))
    if not diff_rows:
        deliverables.text_lines(page, page.max_row + 2, ["本次差异明细为空。"], span=len(diff_headers))

    rollup_headers, rollup_rows = sheets_data["rollup"]
    rollup_headers = rollup_headers or ROLLUP_FIELDS
    deliverables.sheet(book, "按工厂汇总", rollup_headers,
                       _rows_for(rollup_rows, rollup_headers, numeric_columns, integer_columns),
                       title=f"按工厂/仓库汇总（{len(rollup_rows)} 行）",
                       formats=_formats(rollup_headers, numeric_columns, integer_columns))

    excluded_headers, excluded_rows = sheets_data["excluded_raw"]
    excluded_headers = excluded_headers or EXCLUDED_FIELDS
    page = deliverables.sheet(book, "S05排除_理由56", excluded_headers,
                              _rows_for(excluded_rows, excluded_headers, numeric_columns, integer_columns),
                              title=f"S05 理由56排除明细（{len(excluded_rows)} 行）",
                              formats=_formats(excluded_headers, numeric_columns, integer_columns))
    if not excluded_rows:
        deliverables.text_lines(page, page.max_row + 2, ["未提取到理由56排除明细。"], span=len(excluded_headers))

    unit_headers, unit_rows = sheets_data["units"]
    unit_headers = unit_headers or UNIT_FIELDS
    page = deliverables.sheet(book, "页面子单单位", unit_headers,
                              _rows_for(unit_rows, unit_headers, numeric_columns, integer_columns),
                              title=f"页面子单单位分布（{len(unit_rows)} 行）",
                              formats=_formats(unit_headers, numeric_columns, integer_columns))
    if not unit_rows:
        deliverables.text_lines(page, page.max_row + 2, ["未提取到页面子单单位记录。"], span=len(unit_headers))
    return book


def _narrative(month, checks, context, diffs, sheets_data):
    sections = [
        ("分项核对明细", _checks_table_lines(checks, diffs)),
        ("主核对规则结果", _rules_section(checks, diffs)),
        ("取数上下文", [f"- {line}" for line in _context_lines(context)]),
        ("S05 排除与口径", [f"- {line}" for line in _s05_lines(checks, context, sheets_data["excluded_raw"][1])]),
    ]
    files = ["核对报告.md", "钉钉回复.txt", sheets_data["workbook"].name]
    for name in ("核对摘要.md", "results.json", "results.csv", "differences.csv",
                 "factory_warehouse_rollup.csv", "damage_56_excluded.csv",
                 "sales_summary_unit_availability.csv"):
        if (Path(sheets_data["out_dir"]) / name).exists() or name == "核对报告.md" or name == "钉钉回复.txt":
            if name not in files:
                files.append(name)
    sections.append(("配套文件", [f"- {name}" for name in files]))
    return sections


def render(out_dir, stamp=None):
    out_dir = Path(out_dir)
    results_path = out_dir / "results.json"
    if not results_path.is_file():
        raise FileNotFoundError(f"缺少 results.json：{results_path}")
    results = json.loads(results_path.read_text(encoding="utf-8"))
    month = results.get("month") or ""
    if month:
        # Validate the month string without requiring an argparse parser.
        try:
            month_bounds(month)
        except ValueError:
            raise ValueError("results.json 的 month 必须是 YYYY-MM 格式")
    checks = results.get("checks") or []
    context = results.get("context") or {}
    diff_headers, diffs = _read_csv(out_dir / "differences.csv")
    rollup_headers, rollup = _read_csv(out_dir / "factory_warehouse_rollup.csv")
    excluded_headers, excluded = _read_csv(out_dir / "damage_56_excluded.csv")
    unit_headers, units = _read_csv(out_dir / "sales_summary_unit_availability.csv")
    if not units:
        unit_headers, units = _read_csv(out_dir / "sales_source_unit_availability.csv")

    stamp_value = _stamp_value(out_dir, results)
    resolved = deliverables.date_stamp(stamp_value, stamp)
    report = build_report(month, checks, diffs)
    start, end = month_bounds(month) if month else ("", "")
    workbook_name = deliverables.standard_xlsx(month, SUBJECT, resolved)
    workbook_path = out_dir / workbook_name
    sheets_data = {
        "start": start,
        "end": end,
        "stamp": resolved,
        "stamp_value": stamp_value,
        "diffs": (diff_headers, diffs),
        "rollup": (rollup_headers, rollup),
        "excluded": excluded,
        "excluded_raw": (excluded_headers, excluded),
        "units": (unit_headers, units),
        "workbook": workbook_path,
        "out_dir": out_dir,
    }
    book = _build_workbook(report, month, checks, context, diff_headers, sheets_data)
    deliverables.save(book, workbook_path)

    meta = [
        ("账期", f"{deliverables.month_label(month)}（{start} 至 {end}，不含结束日）" if month else "—"),
        ("数据时间", stamp_value or "—"),
        ("报告日期", f"{resolved[:4]}-{resolved[4:6]}-{resolved[6:]}"),
        ("数据源", "fms_cost / erp_iom / mes_order（只读）"),
    ]
    sections = _narrative(month, checks, context, diffs, sheets_data)
    notes = [
        "数量按基本单位核对；不同单位数量合计仅作勾稽。",
        "差额按左侧（FMS）减右侧（业务/页面/IOM/MES）计算。",
        "本报告由技能内置脚本按核对结果自动生成。",
        "全程只读，未修改业务数据。",
    ]
    main = [r for r in checks if r.get("check") == "主核对"]
    passed = sum(1 for r in main if r.get("status") in ("通过", "一致"))
    reply_extra = (f"共 {len(checks)} 项子核对（主核对 {len(main)} 条，通过 {passed} 条），"
                   f"差异明细 {len(diffs)} 行。")
    deliverables.write_deliverables(
        out_dir, month, REPLY_SUBJECT, report, stamp=resolved, queried_at=None, tab="核对总览",
        meta=meta, sections=sections, notes=notes, reply_extra=reply_extra)
    return {
        "workbook": workbook_path,
        "narrative": out_dir / "核对报告.md",
        "reply": out_dir / "钉钉回复.txt",
        "stamp": resolved,
        "sheets": [sheet.title for sheet in book.worksheets],
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从已生成的销售日志核对结果离线导出工作簿与文案")
    parser.add_argument("--out", required=True, type=Path, help="取数与核对输出目录")
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取数据时间戳")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    info = render(args.out, stamp=args.stamp)
    print(info["workbook"], info["stamp"])
