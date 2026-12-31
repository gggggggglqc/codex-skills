"""Deterministic workbook, narrative and DingTalk reply for inventory balance."""
import json
from decimal import Decimal
from pathlib import Path

import deliverables
from reporting import Report, decimal, display

SUBJECT = '存货余额核对'
REPLY_SUBJECT = '存货余额'
QTY_FMT = '#,##0.######'
MONEY = deliverables.MONEY


def _d(value):
    if value in (None, ""):
        return None
    try:
        return decimal(value)
    except Exception:
        return None


def _fmt(value):
    if value in (None, ""):
        return "—"
    number = _d(value)
    if isinstance(number, Decimal):
        return display(number)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value)


def _label(value):
    return "—" if value in (None, "") else str(value)


def _stamp_value(data):
    for key in ("queried_at", "取数时间", "generated_at", "数据时间戳", "timestamp"):
        if data.get(key):
            return data[key]
    return None


def build_report(data, source_name="stock.json"):
    month = data.get("month", "")
    report = Report(f"{month} 存货余额核对",
                    f"区域 {_label(data.get('district'))}，核算组织 2，账套 5，组织 {_label(data.get('org'))}，"
                    f"账簿 {_label(data.get('book'))}，期间 {_label(data.get('fiscal_period'))}。"
                    "按汇总值列原差额，逐物料及凭证另核。")

    def add(label, basis, left, right, note, temporary=False):
        left, right = _d(left), _d(right)
        delta = left - right if None not in (left, right) else None
        state = "缺数据" if delta is None else "有差异" if delta else "暂核一致" if temporary else "一致"
        report.add(label, state, basis, left, right, delta, note, source_name)

    rollforward = data.get("rollforward") or []
    for row in rollforward:
        metric = row.get("metric")
        add("收发存" + ("数量" if metric == "qty" else "金额"), "明细期末 / 倒算期末",
            row.get("closing"), row.get("calculated_closing"),
            "按期初＋收入－发出复算。检查调整是否已计入。")
    ending = next((_d(row.get("closing")) for row in rollforward if row.get("metric") == "amount"), None)
    stock_cost = data.get("stock_cost") or {}
    stock = _d(stock_cost.get("closing_amount"))
    add("期末金额", "IMC 成本表 / 收发存明细", stock, ending,
        "有差异先核对计价进度和两表覆盖范围。")
    mode = data.get("ledger_mode") or ""
    add("1403.01 原材料", "IMC 成本表 / 总账净额", stock, data.get("ledger_net"),
        data.get("status") or (mode + "。核算维度为空，借方减贷方。" +
                               ("需与余额表查询结果复核。" if "暂算" in mode else "")),
        "暂算" in mode)
    report.add("分组发生额及凭证", "未执行", note="分组、成本调整和实际分录需另核。")
    return report


def _rollforward_lines(data):
    lines = []
    for row in data.get("rollforward") or []:
        metric = "数量" if row.get("metric") == "qty" else "金额" if row.get("metric") == "amount" else str(row.get("metric"))
        lines.append(
            f"{metric}：期初 {_fmt(row.get('opening'))}，收入 {_fmt(row.get('income'))}，"
            f"发出 {_fmt(row.get('delivery'))}，倒算期末 {_fmt(row.get('calculated_closing'))}，"
            f"明细期末 {_fmt(row.get('closing'))}，差额 {_fmt(row.get('difference'))}。")
    if not lines:
        lines.append("未取到收发存复算行。")
    return lines


def _ledger_lines(data):
    lines = []
    if data.get("ledger_mode"):
        lines.append(f"总账口径：{data['ledger_mode']}。")
    if data.get("ledger_net") not in (None, ""):
        lines.append(f"总账 1403.01 空维度净额：{_fmt(data.get('ledger_net'))}；"
                     f"IMC 成本表减总账：{_fmt(data.get('stock_minus_ledger'))}。")
    if data.get("status"):
        lines.append(f"总账状态：{data['status']}。")
    periods = data.get("accounting_period") or []
    if periods:
        for row in periods:
            lines.append("会计期间：" + "，".join(f"{k}={_fmt(v)}" for k, v in row.items()) + "。")
    else:
        lines.append("会计期间：未取到唯一期间记录。")
    balances = data.get("ledger_rows") or []
    if balances:
        for row in balances:
            lines.append("空维度余额：" + "，".join(f"{k}={_fmt(v)}" for k, v in row.items()) + "。")
    else:
        lines.append("空维度余额：未取到余额行。")
    flows = data.get("voucher_occurrence_by_status") or []
    if flows:
        for row in flows:
            lines.append("凭证发生额：" + "，".join(f"{k}={_fmt(v)}" for k, v in row.items()) + "。")
    else:
        lines.append("凭证发生额：未取到过账分录。")
    return lines


def _order_type_headers(rows):
    headers = []
    for row in rows:
        for key in row:
            if key not in headers:
                headers.append(key)
    return headers or ["order_type", "in_out_type", "row_count", "balance_qty", "balance_amount",
                       "income_qty", "income_amount", "delivery_qty", "delivery_amount"]


def _order_type_rows(rows, headers):
    numeric = {"balance_qty", "balance_amount", "income_qty", "income_amount",
               "delivery_qty", "delivery_amount"}
    result = []
    for row in rows:
        values = []
        for header in headers:
            value = row.get(header)
            if header in numeric:
                value = _d(value)
            elif header in ("order_type", "in_out_type", "row_count"):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    pass
            values.append("" if value is None else value)
        result.append(values)
    return result


def _build_workbook(report, data, month, workbook_path):
    book = deliverables.workbook()
    rollforward = data.get("rollforward") or []
    extra = [
        ("核对范围", [
            f"计价月：{month}；区域：{_label(data.get('district'))}；组织：{_label(data.get('org'))}，"
            f"账簿：{_label(data.get('book'))}，会计期间：{_label(data.get('fiscal_period'))}。",
            "来源：erp_cost.district_inventory_cost_details / district_stock_cost；"
            "总账侧取 fms_bill 科目 1403.01 空维度余额与凭证。",
            f"总账口径：{data.get('ledger_mode') or data.get('status') or '—'}。",
        ]),
        ("收发存复算", _rollforward_lines(data)),
        ("总账核对", _ledger_lines(data)),
    ]
    deliverables.overview(book, report, extra=extra)

    headers = ["指标", "期初", "收入", "发出", "倒算期末", "明细期末", "差额"]
    rows = []
    for row in rollforward:
        metric = "数量" if row.get("metric") == "qty" else "金额" if row.get("metric") == "amount" else str(row.get("metric"))
        rows.append([metric] + [_d(row.get(k)) for k in
                                ("opening", "income", "delivery", "calculated_closing", "closing", "difference")])
    page = deliverables.sheet(book, "收发存汇总", headers, rows,
                              title=f"收发存复算（{month}，区域 {data.get('district')}）",
                              formats={i: QTY_FMT for i in range(2, len(headers) + 1)})
    if not rows:
        deliverables.text_lines(page, page.max_row + 2, ["未取到收发存复算行。"], span=len(headers))

    details = data.get("order_type_details") or []
    order_headers = _order_type_headers(details)
    deliverables.sheet(book, "单据类型汇总", order_headers, _order_type_rows(details, order_headers),
                       title=f"单据类型收发存汇总（{len(details)} 行）",
                       formats={i: QTY_FMT for i, h in enumerate(order_headers, 1)
                                if h.endswith(("_qty", "_amount"))})

    ledger_headers = []
    for row in data.get("ledger_rows") or []:
        for key in row:
            if key not in ledger_headers:
                ledger_headers.append(key)
    ledger_headers = ledger_headers or ["start_debit", "start_credit", "end_debit", "end_credit"]
    ledger_rows = []
    for row in data.get("ledger_rows") or []:
        ledger_rows.append([_d(row.get(h)) if h not in ("row_count", "voucher_status", "close_account_status")
                            else row.get(h) for h in ledger_headers])
    page = deliverables.sheet(book, "总账与凭证", ledger_headers, ledger_rows,
                              title=f"总账空维度余额（1403.01，{month}）",
                              formats={i: MONEY for i, h in enumerate(ledger_headers, 1)
                                       if h not in ("row_count", "voucher_status", "close_account_status")})
    deliverables.text_lines(page, page.max_row + 2, _ledger_lines(data), span=max(len(ledger_headers), 1))

    scope_rows = [
        ["计价月", month],
        ["范围", f"区域 {_label(data.get('district'))}，核算组织 2（工厂），组织 {_label(data.get('org'))}，"
                 f"账簿 {_label(data.get('book'))}，会计期间 {_label(data.get('fiscal_period'))}"],
        ["IMC 来源", "erp_cost.district_inventory_cost_details（收发存明细）、"
                     "erp_cost.district_stock_cost（库存成本结存）"],
        ["总账来源", "fms_bill.term_end_close、term_start_balance、voucher / voucher_detail"
                     "（科目 1403.01，核算维度为空，CNY）"],
        ["复算口径", "期末＝期初＋收入－发出；总账净额＝借方－贷方；差额＝IMC 成本表期末－总账净额"],
        ["总账状态", data.get("ledger_mode") or data.get("status") or "—"],
        ["数据时间", data.get("queried_at") or data.get("取数时间") or "—"],
        ["只读说明", "全程只读，未修改业务数据；按汇总值列原差额，逐物料及凭证另核。"],
    ]
    deliverables.sheet(book, "口径与限制", ["项目", "内容"], scope_rows, title="口径与限制")
    return book


def _narrative(data, source_name):
    sections = [
        ("收发存复算", [f"- {line}" for line in _rollforward_lines(data)]),
        ("总账与凭证", [f"- {line}" for line in _ledger_lines(data)]),
        ("单据类型发生额", [
            f"- order_type={row.get('order_type')}，in_out_type={row.get('in_out_type')}："
            f"记录 {row.get('row_count', '—')}，收入数量 {_fmt(row.get('income_qty'))} / 金额 {_fmt(row.get('income_amount'))}，"
            f"发出数量 {_fmt(row.get('delivery_qty'))} / 金额 {_fmt(row.get('delivery_amount'))}，"
            f"结存数量 {_fmt(row.get('balance_qty'))} / 金额 {_fmt(row.get('balance_amount'))}。"
            for row in data.get("order_type_details") or []
        ]),
        ("配套文件", [
            f"- {source_name}（核对结果 JSON）",
            f"- {deliverables.standard_xlsx(data.get('month'), SUBJECT, data.get('_resolved_stamp', ''))}（工作簿）",
            "- 核对报告.md、钉钉回复.txt",
        ]),
    ]
    if not sections[2][1]:
        sections[2] = ("单据类型发生额", ["- 未取到单据类型汇总记录。"])
    return sections


def render(json_path, out_dir=None, stamp=None):
    json_path = Path(json_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    out_dir = Path(out_dir) if out_dir else json_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    month = data.get("month") or ""
    stamp_source = _stamp_value(data)
    resolved = deliverables.date_stamp(stamp_source, stamp)
    report = build_report(data, json_path.name)
    workbook_name = deliverables.standard_xlsx(month, SUBJECT, resolved)
    workbook_path = out_dir / workbook_name
    data_for_book = {**data, "_resolved_stamp": resolved}
    book = _build_workbook(report, data_for_book, month, workbook_path)
    deliverables.save(book, workbook_path)

    meta = [
        ("月份", deliverables.month_label(month) or month or "—"),
        ("区域 / 组织 / 账簿 / 期间",
         f"{_label(data.get('district'))} / {_label(data.get('org'))} / {_label(data.get('book'))} / "
         f"{_label(data.get('fiscal_period'))}"),
        ("总账口径", data.get("ledger_mode") or data.get("status") or "—"),
        ("数据时间", stamp_source or "—"),
        ("报告日期", f"{resolved[:4]}-{resolved[4:6]}-{resolved[6:]}"),
    ]
    sections = _narrative(data_for_book, json_path.name)
    notes = [
        "按汇总值列原差额，逐物料及凭证另核。",
        "差额按左侧（IMC 成本表 / 收发存明细）减右侧（倒算期末 / 总账净额）计算。",
        "本报告由技能内置脚本按核对结果自动生成。",
        "全程只读，未修改业务数据。",
    ]
    extra = f"总账口径：{data.get('ledger_mode') or data.get('status') or '—'}。" if (data.get('ledger_mode') or data.get('status')) else None
    deliverables.write_deliverables(
        out_dir, month, REPLY_SUBJECT, report, stamp=resolved, queried_at=None, tab="核对总览",
        meta=meta, sections=sections, notes=notes, reply_extra=extra)
    return {
        "workbook": workbook_path,
        "narrative": out_dir / "核对报告.md",
        "reply": out_dir / "钉钉回复.txt",
        "stamp": resolved,
        "sheets": [sheet.title for sheet in book.worksheets],
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从存货余额核对 JSON 离线生成工作簿与文案")
    parser.add_argument("json_path", type=Path)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--stamp", help="报告日期 YYYYMMDD，默认取数据时间戳")
    args = parser.parse_args()
    if args.stamp and (len(args.stamp) != 8 or not args.stamp.isdigit()):
        parser.error("--stamp 需为 YYYYMMDD")
    info = render(args.json_path, out_dir=args.out_dir, stamp=args.stamp)
    print(info["workbook"], info["stamp"])
