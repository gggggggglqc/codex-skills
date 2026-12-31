"""工厂规则 10、11 的确定性交付物：工作簿、核对报告与钉钉回复。"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import csv
import json
import re

from deliverables import (date_stamp, month_label, overview, save, sheet,
                          standard_xlsx, write_deliverables, workbook)
from reporting import NUMBER, Report, VERSION, display

RULE10_SUBJECT = '存货成本平衡核对'
RULE11_SUBJECT = '两侧成本一致性核对'
RULE10_FIELDS = ['月份', '人工费', '制造费用', '委外加工费', '存货领料成本', '投入合计',
                 '存货完工入库金额', '产出减投入', '差额（元，保留两位）', '结论', '说明']
RULE10_AMOUNTS = {'人工费', '制造费用', '委外加工费', '存货领料成本', '投入合计',
                  '存货完工入库金额', '产出减投入', '差额（元，保留两位）'}


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _total(rows, key):
    values = [row[key] for row in rows]
    if not values or any(value is None for value in values):
        return None
    return sum(values, Decimal(0))


def _parse_month_note(directory):
    note = directory / "核对摘要.md"
    if note.exists():
        match = re.search(r"\d{4}-\d{2}", note.read_text(encoding="utf-8"))
        if match:
            return match.group(0)
    return ""


def _resolve(source, out_dir):
    if isinstance(source, dict):
        directory = Path(out_dir) if out_dir else Path(source.get("directory", "."))
        return directory, source
    path = Path(source)
    if path.is_dir():
        summary = {}
        summary_file = path / "summary.json"
        if summary_file.exists():
            summary = json.loads(summary_file.read_text(encoding="utf-8"))
        return path, summary
    if path.suffix == ".json":
        summary = json.loads(path.read_text(encoding="utf-8"))
        return path.parent, summary
    return path.parent, {}


def _read_csv(path):
    if not Path(path).exists():
        return None, []
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        headers = list(reader.fieldnames or [])
        rows = list(reader)
    return headers, rows


def _coerce(headers, rows, text_fields):
    result = []
    for row in rows:
        values = []
        for header in headers:
            value = row.get(header)
            if value in (None, ""):
                values.append(None)
            elif header in text_fields:
                values.append(value)
            else:
                number = _dec(value)
                values.append(number if number is not None else value)
        result.append(values)
    return result


def _pad(rows, length):
    return [list(row) + [None] * (length - len(row)) for row in rows]


def _note_row(length, message):
    return [["（未提供）", message] + [None] * (length - 2)]


def _scope_line(month, summary):
    scope = summary.get("scope") if isinstance(summary, dict) else None
    if isinstance(scope, dict):
        parts = []
        if scope.get("org") is not None:
            parts.append(f"核算组织 {scope['org']}")
        if scope.get("districts"):
            parts.append("区域 " + "、".join(str(x) for x in scope["districts"]))
        if scope.get("factories"):
            parts.append("工厂 " + "、".join(str(x) for x in scope["factories"]))
        if parts:
            return f"{month}（完整自然月）；" + "；".join(parts) + "；整组核对，金额单位为元。"
    return f"{month}（完整自然月）；整组核对，金额单位为元。"


def render_rule10(rule10_dir_or_summary, out_dir=None, stamp=None, *, deliver=True):
    directory, summary = _resolve(rule10_dir_or_summary, out_dir)
    out = Path(out_dir) if out_dir else directory
    out.mkdir(parents=True, exist_ok=True)
    headers, raw_rows = _read_csv(directory / "规则10存货平衡.csv")
    if headers is None:
        headers = list(RULE10_FIELDS)
    if raw_rows:
        row = raw_rows[0]
    elif isinstance(summary.get("rule10"), dict):
        row = summary["rule10"]
        headers = headers or list(row.keys())
    else:
        row = {}
    month = (summary.get("month") or row.get("月份") or
             _parse_month_note(directory) or "")
    final_stamp = date_stamp(summary.get("queried_at"), stamp)

    material = _dec(row.get("存货领料成本"))
    labor = _dec(row.get("人工费"))
    workshop = _dec(row.get("制造费用"))
    outside = _dec(row.get("委外加工费"))
    left = _dec(row.get("存货完工入库金额"))
    right = _dec(row.get("投入合计"))
    delta = _dec(row.get("产出减投入"))
    cents = _dec(row.get("差额（元，保留两位）"))
    state = row.get("结论") or ("无可比记录" if not row else "待核")
    if state not in ("一致", "有差异", "待核", "缺数据", "无可比记录", "取数失败", "暂核一致"):
        state = "待核"
    note = row.get("说明") or ""
    if delta not in (None, 0) and cents == 0 and "尾差" not in note:
        note = ("原值有尾差，按分为零。" + note).strip()

    report = Report(f"{month} 存货成本平衡核对",
                    f"{month} 生产成本专项规则10。存货投入产出口径：产出为存货完工入库（57），"
                    "投入为存货领料（166）加主产品根行人工费、制造费用、委外加工费。"
                    "整组核对，金额单位为元，原差额与按分差额分别保留。")
    if row:
        report.add("10 存货投入产出", state, "存货完工 / 存货领料及本级费用",
                   left, right, delta, note, "规则10存货平衡.csv")
    else:
        report.add("10 存货投入产出", "无可比记录", "存货完工 / 存货领料及本级费用",
                   note="规则10存货平衡.csv 无记录。", detail="规则10存货平衡.csv")

    book = workbook()
    overview(book, report, extra=[
        ("核对范围与口径", [
            f"范围：{_scope_line(month, summary)}",
            "规则10口径：产出取存货成本明细 order_type=57 的 income_amount；"
            "投入取 order_type=166 的 delivery_amount 加主产品根行 labor_cost、workshop_cost、outside_cost。",
            f"数据文件：规则10存货平衡.csv（当前 {len(raw_rows):,} 行）",
        ]),
    ])

    value_rows = _coerce(headers, [row] if row else [], {"月份", "结论", "说明"})
    formats = {index: NUMBER for index, name in enumerate(headers, 1) if name in RULE10_AMOUNTS}
    status_col = headers.index("结论") + 1 if "结论" in headers else None
    sheet(book, "规则10存货平衡", headers, _pad(value_rows, len(headers)),
          formats=formats, status_col=status_col)

    factory_headers, factory_rows = _read_csv(directory / "分厂汇总.csv")
    if factory_headers:
        text = {"工厂编码", "完工仓编码", "区域编码"}
        sheet(book, "分厂汇总", factory_headers,
              _coerce(factory_headers, factory_rows, text))
    else:
        fallback = ['工厂编码', '完工仓编码', '区域编码', '存货完工入库金额（57）', '还原产出总成本',
                    '完工减还原', '直接领料成本（参考）', '人工费', '制造费用', '委外加工费',
                    '投入合计（直接领料参考）', '产出减投入（参考）']
        sheet(book, "分厂汇总", fallback,
              _note_row(len(fallback), "本次运行目录未包含分厂汇总.csv，分厂维度需在取数阶段补充。"))

    warehouse_headers, warehouse_rows = _read_csv(directory / "分仓及区域明细.csv")
    if warehouse_headers:
        sheet(book, "分仓及区域明细", warehouse_headers, warehouse_rows)
    else:
        detail_headers, detail_rows = _read_csv(directory / "完工差异物料.csv")
        if detail_headers and detail_rows:
            groups = defaultdict(lambda: {"stock": Decimal(0), "restore": Decimal(0),
                                          "diff": Decimal(0), "n": 0, "tail": 0})
            for detail in detail_rows:
                key = detail.get("完工仓编码", "")
                group = groups[key]
                group["stock"] += _dec(detail.get("57入库金额")) or Decimal(0)
                group["restore"] += _dec(detail.get("还原产出总成本")) or Decimal(0)
                group["diff"] += _dec(detail.get("差额（57减还原）")) or Decimal(0)
                group["n"] += 1
                if detail.get("是否尾差") == "是" or detail.get("尾差判定") == "尾差":
                    group["tail"] += 1
            headers2 = ['完工仓编码', '存货完工入库金额（57）', '还原产出总成本',
                        '差额（完工减还原）', '57明细组数', '有尾差物料组数']
            rows2 = [[wh, group["stock"], group["restore"], group["diff"], group["n"], group["tail"]]
                     for wh, group in sorted(groups.items())]
            sheet(book, "分仓及区域明细", headers2, rows2,
                  formats={2: NUMBER, 3: NUMBER, 4: NUMBER})
        else:
            fallback = ['完工仓编码', '存货完工入库金额（57）', '还原产出总成本',
                        '差额（完工减还原）', '57明细组数', '有尾差物料组数']
            sheet(book, "分仓及区域明细", fallback,
                  _note_row(len(fallback), "本次运行目录未包含分仓及区域明细或完工差异物料数据。"))

    detail_headers, detail_rows = _read_csv(directory / "完工差异物料.csv")
    if detail_headers:
        text = {"完工仓编码", "工厂编码", "区域编码", "物料编码", "57成本来源", "尾差判定", "是否尾差"}
        sheet(book, "完工差异物料", detail_headers,
              _coerce(detail_headers, detail_rows, text))
    else:
        fallback = ['完工仓编码', '工厂编码', '区域编码', '物料编码', '57入库数量', '57入库金额',
                    '57成本来源', '还原产出总成本', '差额（57减还原）', '尾差判定']
        sheet(book, "完工差异物料", fallback,
              _note_row(len(fallback), "本次运行目录未包含完工差异物料.csv。"))

    scope_rows = [
        ["核算月份", month],
        ["范围", _scope_line(month, summary)],
        ["结论", f"{state}；{note}".strip("；")],
        ["规则10口径-产出", "erp_cost.district_inventory_cost_details 中 order_type=57 的 income_amount 合计（保留原符号）"],
        ["规则10口径-投入", "同表 order_type=166 的 delivery_amount 合计 ＋ erp_cost.produce_cost_detail 同月 "
                          "parent_id='root' 且 product_type=1 主产品根行的 labor_cost、workshop_cost、outside_cost 合计"],
        ["产出金额", display(left)],
        ["投入合计", display(right)],
        ["产出减投入", display(delta)],
        ["差额（保留两位）", display(cents)],
        ["输出文件", "规则10存货平衡.csv、核对摘要.md、核对报告.md、钉钉回复.txt"],
        ["技能版本", VERSION],
    ]
    sheet(book, "核对范围与口径", ["项目", "内容"], scope_rows, widths=[24, 110])

    xlsx = out / standard_xlsx(month, RULE10_SUBJECT, final_stamp)
    save(book, xlsx)

    sections = [("投入构成", [
        f"- 存货领料成本：{display(material)}",
        f"- 人工费：{display(labor)}，制造费用：{display(workshop)}，委外加工费：{display(outside)}",
        f"- 投入合计：{display(right)}；产出：{display(left)}；差额：{display(delta)}（按分 {display(cents)}）。",
    ])]
    if deliver:
        write_deliverables(out, month, RULE10_SUBJECT, report, stamp=final_stamp, tab="核对总览",
                           meta=[("核算月份", month_label(month)),
                                 ("范围", _scope_line(month, summary)),
                                 ("数据文件", "规则10存货平衡.csv")],
                           sections=sections,
                           notes=["本报告由技能内置脚本按 规则10存货平衡.csv 自动生成。",
                                  "金额按原精度核对，按分差额仅用于展示；全程只读，未修改业务数据。"])
    return {"xlsx": str(xlsx), "report": str(out / "核对报告.md"),
            "reply": str(out / "钉钉回复.txt"), "stamp": final_stamp,
            "month": month, "sheets": list(book.sheetnames), "report_obj": report}


def _rule11_rows(rows, has_warehouse):
    result = []
    for row in rows:
        result.append({
            "warehouse": (row.get("完工仓编码") or "").strip() if has_warehouse else "",
            "material": (row.get("物料编码") or "").strip(),
            "stock": _dec(row.get("存货金额")),
            "restore": _dec(row.get("还原金额")),
            "diff": _dec(row.get("存货减还原")),
            "cent": _dec(row.get("按分差额")) or Decimal(0),
            "state": (row.get("结论") or "").strip(),
            "note": row.get("说明") or "",
        })
    return result


def _state_of(rows, cent_nz):
    if not rows:
        return "无可比记录"
    if any(row["state"] == "待核" for row in rows):
        return "待核"
    if cent_nz:
        return "有差异"
    return "一致"


def _judged(row, mark_tail=False):
    if row["cent"] == 0:
        if mark_tail and row["state"] == "有差异":
            return "尾差（按分一致）"
        return "一致"
    return "有差异"


def render_rule11(rule11_dir_or_summary, out_dir=None, stamp=None, *, deliver=True):
    directory, summary = _resolve(rule11_dir_or_summary, out_dir)
    out = Path(out_dir) if out_dir else directory
    out.mkdir(parents=True, exist_ok=True)
    a_headers, a_raw = _read_csv(directory / "规则11A领料对比.csv")
    b_headers, b_raw = _read_csv(directory / "规则11B完工对比.csv")
    if not a_raw and not b_raw:
        raise FileNotFoundError(directory / "规则11A领料对比.csv")
    month = summary.get("month") or _parse_month_note(directory)
    final_stamp = date_stamp(summary.get("queried_at"), stamp)
    a_rows = _rule11_rows(a_raw, False)
    b_rows = _rule11_rows(b_raw, True)

    a_stock, a_restore, a_diff = (_total(a_rows, key) for key in ("stock", "restore", "diff"))
    b_stock, b_restore, b_diff = (_total(b_rows, key) for key in ("stock", "restore", "diff"))
    a_raw_nz = [row for row in a_rows if row["diff"] not in (None, 0)]
    a_cent_nz = [row for row in a_rows if row["cent"] != 0]
    b_raw_nz = [row for row in b_rows if row["diff"] not in (None, 0)]
    b_cent_nz = [row for row in b_rows if row["cent"] != 0]
    b_pos = sum((row["cent"] for row in b_cent_nz if row["cent"] > 0), Decimal(0))
    b_neg = sum((row["cent"] for row in b_cent_nz if row["cent"] < 0), Decimal(0))
    a_state = _state_of(a_rows, len(a_cent_nz))
    b_state = _state_of(b_rows, len(b_cent_nz))

    warehouses = defaultdict(lambda: {"n": 0, "stock": Decimal(0), "restore": Decimal(0),
                                      "diff": Decimal(0), "raw": 0, "cent": 0,
                                      "pos": Decimal(0), "neg": Decimal(0)})
    for row in b_rows:
        group = warehouses[row["warehouse"]]
        group["n"] += 1
        group["stock"] += row["stock"] or Decimal(0)
        group["restore"] += row["restore"] or Decimal(0)
        group["diff"] += row["diff"] or Decimal(0)
        if row["diff"] not in (None, 0):
            group["raw"] += 1
        if row["cent"] != 0:
            group["cent"] += 1
            if row["cent"] > 0:
                group["pos"] += row["cent"]
            else:
                group["neg"] += row["cent"]

    report = Report(f"{month} 两侧成本一致性核对",
                    f"{month} 生产成本专项规则11。11A 比较存货领料（166）与实际还原直接领料；"
                    "11B 比较存货完工入库（57）与实际还原主副产品生产总成本。整组核对，"
                    "金额单位为元，原差额与按分差额分别保留。")
    if a_rows:
        note_a = (f"核对组合 {len(a_rows):,} 组，原值非零 {len(a_raw_nz):,} 组，"
                  f"按分非零 {len(a_cent_nz):,} 组。")
        if a_state == "一致" and a_raw_nz:
            note_a += "仅 7 位以内小数尾差，按分为零。"
        report.add("11A 领料成本", a_state, "存货领料（166） / 实际还原直接领料",
                   a_stock, a_restore, a_diff, note_a, "规则11A领料对比.csv")
    else:
        report.add("11A 领料成本", "无可比记录", "存货领料（166） / 实际还原直接领料",
                   note="规则11A领料对比.csv 无记录。", detail="规则11A领料对比.csv")
    if b_rows:
        note_b = (f"核对组合 {len(b_rows):,} 组，原值非零 {len(b_raw_nz):,} 组，"
                  f"按分非零 {len(b_cent_nz):,} 组（按分正差 {display(b_pos)} / 负差 {display(b_neg)}）。")
        if b_state == "一致" and b_raw_nz:
            note_b += "仅尾差，按分为零。"
        report.add("11B 完工成本", b_state, "存货完工（57） / 实际还原主副产品总成本",
                   b_stock, b_restore, b_diff, note_b, "规则11B完工对比.csv")
    else:
        report.add("11B 完工成本", "无可比记录", "存货完工（57） / 实际还原主副产品总成本",
                   note="规则11B完工对比.csv 无记录。", detail="规则11B完工对比.csv")

    book = workbook()
    overview(book, report, extra=[
        ("核对范围与口径", [
            f"范围：{_scope_line(month, summary)}",
            "11A 口径：存货领料成本取 order_type=166 的 delivery_amount，对实际还原主产品第一层 pick_material_cost。",
            "11B 口径：存货完工入库金额取 order_type=57 的 income_amount，对实际还原根行 total_cost。",
        ]),
    ])

    a_headers_out = ['物料编码', '存货金额', '还原金额', '存货减还原', '按分差额',
                     '脚本原结论', '按分结论', '说明']
    a_values = [[row["material"], row["stock"], row["restore"], row["diff"], row["cent"],
                 row["state"], _judged(row, mark_tail=True), row["note"]]
                for row in a_rows]
    sheet(book, "规则11A领料对比", a_headers_out, a_values,
          formats={2: NUMBER, 3: NUMBER, 4: NUMBER, 5: NUMBER},
          status_col=6, widths=[16, 18, 18, 14, 10, 14, 18, 26])

    b_headers_out = ['完工仓编码', '物料编码', '存货金额', '还原金额', '存货减还原', '按分差额',
                     '脚本原结论', '按分结论', '说明']
    b_values = [[row["warehouse"], row["material"], row["stock"], row["restore"], row["diff"],
                 row["cent"], row["state"], _judged(row), row["note"]]
                for row in b_rows]
    sheet(book, "规则11B完工对比", b_headers_out, b_values,
          formats={3: NUMBER, 4: NUMBER, 5: NUMBER, 6: NUMBER},
          status_col=7, widths=[12, 16, 18, 18, 14, 10, 14, 12, 26])

    wh_headers = ['完工仓编码', '核对组合数', '存货完工入库金额（57）', '实际还原主副产品总成本',
                  '存货减还原', '按分差额合计', '原值微差组数', '按分非零组数',
                  '按分正差合计', '按分负差合计']
    wh_rows = []
    for wh in sorted(warehouses):
        group = warehouses[wh]
        wh_rows.append([wh, group["n"], group["stock"], group["restore"], group["diff"],
                        group["diff"].quantize(Decimal("0.01")), group["raw"], group["cent"],
                        group["pos"], group["neg"]])
    if b_rows:
        wh_rows.append(["合计", len(b_rows), b_stock or Decimal(0), b_restore or Decimal(0),
                        b_diff or Decimal(0), (b_diff or Decimal(0)).quantize(Decimal("0.01")),
                        len(b_raw_nz), len(b_cent_nz), b_pos, b_neg])
    sheet(book, "11B分仓汇总", wh_headers, wh_rows,
          formats={3: NUMBER, 4: NUMBER, 5: NUMBER, 6: NUMBER, 9: NUMBER, 10: NUMBER},
          widths=[12, 12, 22, 22, 14, 14, 12, 12, 14, 14])

    top_headers = ['完工仓编码', '物料编码', '存货金额', '还原金额', '存货减还原', '按分差额', '说明']
    top = sorted(b_raw_nz, key=lambda row: abs(row["diff"]), reverse=True)[:20]
    top_rows = [[row["warehouse"], row["material"], row["stock"], row["restore"], row["diff"],
                 row["cent"], row["note"]] for row in top]
    sheet(book, "11B差异TOP20", top_headers, top_rows,
          formats={3: NUMBER, 4: NUMBER, 5: NUMBER, 6: NUMBER},
          widths=[12, 16, 20, 20, 14, 10, 26])

    tail_headers = ['物料编码', '存货金额', '还原金额', '存货减还原', '按分差额']
    tail = [row for row in a_raw_nz if row["cent"] == 0]
    tail_rows = [[row["material"], row["stock"], row["restore"], row["diff"], row["cent"]]
                 for row in sorted(tail, key=lambda item: item["diff"])]
    sheet(book, "11A尾差明细", tail_headers, tail_rows,
          formats={2: NUMBER, 3: NUMBER, 4: NUMBER, 5: NUMBER}, widths=[16, 20, 20, 16, 12])

    evidence_rows = [
        ["技能版本", VERSION, "production-sales-finance-reconciliation / VERSION 首行"],
        ["成本月", month, "来自运行目录数据"],
        ["11A 核对组合数", f"{len(a_rows):,}", "规则11A领料对比.csv"],
        ["11A 存货金额合计", display(a_stock), "order_type=166 delivery_amount 合计"],
        ["11A 还原金额合计", display(a_restore), "主产品第一层 pick_material_cost 合计"],
        ["11A 存货减还原", display(a_diff), f"原值非零 {len(a_raw_nz):,} 组，按分非零 {len(a_cent_nz):,} 组"],
        ["11B 核对组合数", f"{len(b_rows):,}", "规则11B完工对比.csv"],
        ["11B 存货完工入库金额合计", display(b_stock), "order_type=57 income_amount 合计"],
        ["11B 实际还原主副产品总成本合计", display(b_restore), "produce_cost_detail 根行 total_cost 合计"],
        ["11B 存货减还原", display(b_diff), f"原值非零 {len(b_raw_nz):,} 组，按分非零 {len(b_cent_nz):,} 组"],
        ["11B 按分正差合计", display(b_pos), f"{sum(1 for row in b_cent_nz if row['cent'] > 0):,} 组"],
        ["11B 按分负差合计", display(b_neg), f"{sum(1 for row in b_cent_nz if row['cent'] < 0):,} 组"],
        ["复核关系", f"11B 差额 {display(b_diff)} − 11A 差额 {display(a_diff)} = "
                   f"{display((b_diff or Decimal(0)) - (a_diff or Decimal(0)))}",
         "两侧差额汇总自检"],
        ["数据来源", "规则11A领料对比.csv、规则11B完工对比.csv", "运行目录内明细导出"],
    ]
    sheet(book, "取数证据", ["项目", "取值", "说明"], evidence_rows, widths=[26, 80, 60])

    xlsx = out / standard_xlsx(month, RULE11_SUBJECT, final_stamp)
    save(book, xlsx)

    sections = []
    if b_rows:
        lines = []
        for wh in sorted(warehouses):
            group = warehouses[wh]
            lines.append(f"- {wh}：存货完工 {display(group['stock'])} / 还原 {display(group['restore'])}，"
                         f"差额 {display(group['diff'])}，原值非零 {group['raw']:,} 组，按分非零 {group['cent']:,} 组。")
        sections.append(("11B 分仓汇总", lines))
    if deliver:
        write_deliverables(out, month, RULE11_SUBJECT, report, stamp=final_stamp, tab="核对总览",
                           meta=[("核算月份", month_label(month)),
                                 ("范围", _scope_line(month, summary)),
                                 ("数据文件", "规则11A领料对比.csv、规则11B完工对比.csv")],
                           sections=sections,
                           notes=["本报告由技能内置脚本按规则11明细 CSV 自动生成。",
                                  "原差额与按分差额分别保留；全程只读，未修改业务数据。"])
    return {"xlsx": str(xlsx), "report": str(out / "核对报告.md"),
            "reply": str(out / "钉钉回复.txt"), "stamp": final_stamp,
            "month": month, "sheets": list(book.sheetnames), "report_obj": report}
