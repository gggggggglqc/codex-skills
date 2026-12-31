"""工厂规则 8、9 的确定性交付物：规则 8 工作簿/报告/回复与规则 9 核对报告。"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
import csv
import json
import re

from deliverables import (date_stamp, month_label, overview, save, sheet,
                          standard_xlsx, write_deliverables, write_narrative,
                          write_reply, workbook)
from reporting import NUMBER, Report, VERSION, display

RULE8_SUBJECT = '水口料及领料取价一致性核对'
RULE8_SIDES = (("finance", "财务领料"), ("business", "业务领料"),
               ("picks", "生产直接领用"), ("imc", "IMC 166发出"))
RULE8_SIDE_NAMES = dict(RULE8_SIDES)
RULE8_STATES = {"MATCH": "一致", "DIFF": "有差异", "REVIEW": "待核"}
RULE8_HEADERS = ['核对来源', '工厂编码', '发料仓编码', '物料编码', '区域编码', '核算组织编码',
                 '领料单号或生产成本根行编号', '明细编号', '实际成本来源编码', '应取成本来源编码',
                 '领用数量', '领用金额（元）', '实际单价（元）', '应取单价（元）',
                 '单价差额（实际减应取）', '单价差额（保留两位小数）', '核对结论', '差异或待核原因']
RULE8_NUMERIC = {'领用数量', '领用金额（元）', '实际单价（元）', '应取单价（元）',
                 '单价差额（实际减应取）', '单价差额（保留两位小数）'}
RULE9_STATES = {"MATCH": "一致", "DIFF": "有差异", "REVIEW": "待核"}


def _dec(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _month_from_directory(directory):
    summary_file = directory / "summary.json"
    if summary_file.exists():
        try:
            month = json.loads(summary_file.read_text(encoding="utf-8")).get("month")
            if month:
                return month
        except (OSError, ValueError):
            pass
    note = directory / "核对摘要.md"
    if note.exists():
        match = re.search(r"\d{4}-\d{2}", note.read_text(encoding="utf-8"))
        if match:
            return match.group(0)
    return ""


def _load_summary(source, out_dir):
    if isinstance(source, dict):
        directory = Path(out_dir) if out_dir else Path(source.get("directory", "."))
        return source, directory
    path = Path(source)
    if path.is_dir():
        summary_file = path / "summary.json"
        summary = {}
        if summary_file.exists():
            summary = json.loads(summary_file.read_text(encoding="utf-8"))
        if not summary.get("month"):
            summary["month"] = _month_from_directory(path)
        return summary, path
    if path.suffix == ".json":
        summary = json.loads(path.read_text(encoding="utf-8"))
        if not summary.get("month"):
            summary["month"] = _month_from_directory(path.parent)
        return summary, path.parent
    directory = path.parent
    summary = {"month": _month_from_directory(directory)}
    return summary, directory


def _read_rule8(csv_path, sides):
    total_rows = 0
    state_counts = Counter()
    side_rows = Counter()
    side_states = defaultdict(Counter)
    side_issues = defaultdict(Counter)
    issue_counter = Counter()
    coverage = defaultdict(lambda: {"rows": 0, "docs": set(), "mats": set(), "src": Counter()})
    hints = Counter()
    hint_total = 0
    diff_rows = []
    headers = list(RULE8_HEADERS)
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames:
            headers = list(reader.fieldnames)
        status_index = headers.index("核对结论") if "核对结论" in headers else None
        for row in reader:
            total_rows += 1
            side = (row.get("核对来源") or "").strip()
            state = (row.get("核对结论") or "").strip()
            issue = (row.get("差异或待核原因") or "").strip()
            state_counts[state] += 1
            issue_counter[(side, state, issue)] += 1
            if side in sides:
                side_rows[side] += 1
                side_states[side][state] += 1
                if issue:
                    side_issues[side][issue] += 1
                factory = (row.get("工厂编码") or "").strip() or "（区域维度，无工厂）"
                group = coverage[(side, factory)]
                group["rows"] += 1
                doc = (row.get("领料单号或生产成本根行编号") or "").strip()
                material = (row.get("物料编码") or "").strip()
                if doc:
                    group["docs"].add(doc)
                if material:
                    group["mats"].add(material)
                group["src"][(row.get("实际成本来源编码") or "").strip() or "未记录"] += 1
            else:
                hint_total += 1
                direction = issue.split("仅有")[-1] if "仅有" in issue else issue
                hints[(side, direction)] += 1
            if state == "DIFF":
                values = []
                for index, name in enumerate(headers):
                    value = row.get(name, "")
                    if name in RULE8_NUMERIC:
                        value = _dec(value)
                    elif index == status_index:
                        value = RULE8_STATES.get(value, value)
                    values.append(value)
                diff_rows.append(values)
    return {
        "headers": headers, "total_rows": total_rows, "state_counts": state_counts,
        "side_rows": side_rows, "side_states": side_states, "side_issues": side_issues,
        "issue_counter": issue_counter, "coverage": coverage, "hints": hints,
        "hint_total": hint_total, "diff_rows": diff_rows,
    }


def _rule8_coverage_rows(data):
    rows = []
    coverage = data["coverage"]
    for side, _ in RULE8_SIDES:
        factories = sorted(factory for (s, factory) in coverage if s == side)
        total_docs, total_mats, total_src, total_n = set(), set(), Counter(), 0
        for factory in factories:
            group = coverage[(side, factory)]
            docs = len(group["docs"])
            sources = "；".join(f"{key}:{value:,}" for key, value in
                               sorted(group["src"].items(), key=lambda item: (-item[1], item[0])))
            rows.append([side, factory, group["rows"], docs if side != "imc" else "—",
                         len(group["mats"]), sources])
            total_docs |= group["docs"]
            total_mats |= group["mats"]
            total_src.update(group["src"])
            total_n += group["rows"]
        sources = "；".join(f"{key}:{value:,}" for key, value in
                           sorted(total_src.items(), key=lambda item: (-item[1], item[0])))
        rows.append([side + " 合计", "", total_n, len(total_docs) if side != "imc" else "—",
                     len(total_mats), sources])
    return rows


def _rule8_report(data, month):
    report = Report(f"{month} 水口料及领料取价一致性核对",
                    f"{month} 生产成本专项规则8。按来源逐行核价，不汇总单价；"
                    "覆盖财务领料、业务领料、生产直接领用与 IMC 166 发出。数据来源 rule8.csv，金额单位为元。")
    sides = data["side_rows"]
    for side, label in RULE8_SIDES:
        count = sides.get(side, 0)
        if not count:
            continue
        counts = data["side_states"][side]
        if counts["DIFF"]:
            state = "有差异"
        elif counts["REVIEW"]:
            state = "待核"
        elif counts["MATCH"]:
            state = "一致"
        else:
            state = "无可比记录"
        note = (f"共 {count:,} 行；一致 {counts['MATCH']:,}，有差异 {counts['DIFF']:,}，"
                f"待核 {counts['REVIEW']:,}。")
        if data["side_issues"][side]:
            issue, rows = data["side_issues"][side].most_common(1)[0]
            note += f"主要原因：{issue}（{rows:,} 行）。"
        report.add(f"8 领料取价 · {label}", state, "实际单价 / 应取单价",
                   note=note, detail="rule8.csv")
    if data["hint_total"]:
        report.add("8 单侧提示", "待核", "单侧提示",
                   note=f"关联单据与区域组合单侧出现 {data['hint_total']:,} 条，仅作备查提示，不计入业务差异。",
                   detail="rule8.csv")
    if not report.rows:
        report.add("8 领料取价", "无可比记录", "实际单价 / 应取单价",
                   note="rule8.csv 无记录。", detail="rule8.csv")
    return report


def render(summary_or_run_dir, out_dir=None, stamp=None, *, deliver=True):
    summary, directory = _load_summary(summary_or_run_dir, out_dir)
    out = Path(out_dir) if out_dir else directory
    out.mkdir(parents=True, exist_ok=True)
    csv_path = directory / "rule8.csv"
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)
    month = summary.get("month") or _month_from_directory(directory)
    final_stamp = date_stamp(summary.get("queried_at"), stamp)
    data = _read_rule8(csv_path, RULE8_SIDE_NAMES)
    report = _rule8_report(data, month)

    book = workbook()
    overview(book, report, extra=[
        ("核对范围", [
            f"核算月份：{month_label(month)}",
            f"数据文件：{csv_path.name}（共 {data['total_rows']:,} 行）",
            "规则8按来源逐行核价，不汇总单价；单侧提示为备查项。",
        ]),
    ])
    sheet(book, "取数覆盖", ["核对来源", "工厂编码", "行数", "领料单/成本根行数", "物料数", "实际成本来源分布"],
          _rule8_coverage_rows(data), formats={3: "#,##0"},
          widths=[18, 26, 12, 18, 12, 40])

    cause_rows = [[side, RULE8_STATES.get(state, state), issue, count]
                  for (side, state, issue), count in
                  sorted(data["issue_counter"].items(), key=lambda item: (-item[1], item[0]))]
    sheet(book, "待核原因汇总", ["核对来源", "核对结论", "差异或待核原因", "行数"], cause_rows,
          formats={4: "#,##0"}, status_col=2, widths=[16, 12, 62, 12])

    side_name = {"finance": "财务领料", "business": "业务领料", "imc": "IMC 166", "picks": "生产直接领用"}
    hint_rows = []
    for (kind, direction), count in sorted(data["hints"].items(), key=lambda item: (-item[1], item[0])):
        if kind == "关联单据":
            note = "同一工厂+发料仓+领料单号+物料组合仅一侧出现，属备查提示，提示行不计入业务单量"
        elif kind == "区域":
            note = "同一区域+物料+来源组合仅一侧出现，属备查提示"
        else:
            note = "单侧提示，属备查项"
        hint_rows.append([kind, side_name.get(direction, direction) + "独有", count, note])
    detail_total = data["total_rows"] - data["hint_total"]
    hint_rows.append(["合计", "", data["hint_total"],
                      f"规则8输出共 {data['total_rows']:,} 行 = 明细 {detail_total:,} 行 + "
                      f"单侧提示 {data['hint_total']:,} 行"])
    sheet(book, "单侧提示汇总", ["提示类型", "提示方向", "组合数", "说明"], hint_rows,
          formats={3: "#,##0"}, widths=[14, 20, 10, 66])

    headers = data["headers"]
    if data["diff_rows"]:
        rows = data["diff_rows"]
    else:
        distribution = "，".join(f"{RULE8_STATES.get(state, state or '未知')} {count:,}"
                                 for state, count in sorted(data["state_counts"].items(),
                                                            key=lambda item: (-item[1], item[0])))
        placeholder = ["（无）",
                       f"本次 0 条 DIFF；共 {data['total_rows']:,} 行（{distribution}），"
                       "逐行明细见 raw rule8.csv"]
        rows = [placeholder + [None] * (len(headers) - 2)]
    formats = {index: NUMBER for index, name in enumerate(headers, 1) if name in RULE8_NUMERIC}
    status_col = headers.index("核对结论") + 1 if "核对结论" in headers else None
    sheet(book, "差异明细", headers, rows, formats=formats, status_col=status_col)

    xlsx = out / standard_xlsx(month, RULE8_SUBJECT, final_stamp)
    save(book, xlsx)

    distribution = "，".join(f"{RULE8_STATES.get(state, state or '未知')} {count:,}"
                             for state, count in sorted(data["state_counts"].items(),
                                                        key=lambda item: (-item[1], item[0])))
    sections = [("核对统计", [
        f"- 共 {data['total_rows']:,} 行：{distribution or '无'}。",
        f"- 单侧提示 {data['hint_total']:,} 行，其余为明细核对行。",
        f"- DIFF 行共 {len(data['diff_rows']):,} 行，详见「差异明细」页签与 rule8.csv。",
    ])]
    if deliver:
        write_deliverables(out, month, RULE8_SUBJECT, report, stamp=final_stamp, tab="核对总览",
                           meta=[("核算月份", month_label(month)),
                                 ("数据文件", csv_path.name),
                                 ("核对口径", "按来源逐行核价，不汇总单价")],
                           sections=sections,
                           notes=["本报告由技能内置脚本按 rule8.csv 自动生成。",
                                  "单侧提示为备查项，不等同业务差异；逐行明细保留在 rule8.csv。全程只读。"])
    return {"xlsx": str(xlsx), "report": str(out / "核对报告.md"),
            "reply": str(out / "钉钉回复.txt"), "stamp": final_stamp,
            "month": month, "sheets": list(book.sheetnames), "report_obj": report}


def rule9_report(directory, month=None, factories=None):
    directory = Path(directory)
    if not directory.is_dir():
        directory = directory.parent
    csv_path = directory / "rule9.csv"
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)
    month = month or _month_from_directory(directory)
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    report = Report(f"{month} 规则9 实际成本还原投入产出平衡核对",
                    f"{month} 生产成本专项规则9。按工厂核对实际成本还原投入产出：产出为主产品与副产品根行生产总成本之和；"
                    "投入为主产品直接领料成本加本级人工费、制造费用和委外加工费。差额为产出减投入，按原精度判定，"
                    "按分差额仅用于展示。金额单位为元。")
    seen = set()
    for row in rows:
        factory = row.get("工厂编码", "")
        seen.add(factory)
        code = (row.get("核对结论") or "").strip()
        state = RULE9_STATES.get(code, "待核" if rows else "无可比记录")
        left = _dec(row.get("产出合计"))
        right = _dec(row.get("投入合计"))
        delta = _dec(row.get("差额（产出减投入）"))
        cents = _dec(row.get("差额（保留两位小数）"))
        issue = (row.get("差异或待核原因") or "").strip()
        tail = delta is not None and delta != 0 and (cents is None or cents == 0)
        note = issue or ("原值有尾差，按分为零" if tail else "按工厂核对")
        report.add(f"9 实际还原 {factory}", state, "还原产出 / 还原投入",
                   left, right, delta, note, "rule9.csv")
    if factories is not None:
        for factory in sorted(set(factories) - seen):
            report.add(f"9 实际还原 {factory}", "无可比记录", "还原产出 / 还原投入",
                       note="本月没有根行", detail="rule9.csv")
    if not report.rows:
        report.add("9 实际还原", "无可比记录", "还原产出 / 还原投入",
                   note="rule9.csv 无记录。", detail="rule9.csv")
    return report


def render_rule9_report(directory, month=None, factories=None, *, deliver=True):
    directory = Path(directory)
    if not directory.is_dir():
        directory = directory.parent
    csv_path = directory / "rule9.csv"
    report = rule9_report(directory, month=month, factories=factories)
    month = month or _month_from_directory(directory)
    scope = "全部工厂" if factories is None else "、".join(sorted(set(factories)))
    if not deliver:
        return None
    path = write_narrative(report, directory / "核对报告.md",
                           meta=[("核算月份", month_label(month)),
                                 ("范围", scope),
                                 ("数据文件", csv_path.name)],
                           notes=["本报告由技能内置脚本按 rule9.csv 自动生成。",
                                  "规则9工作簿与既有「规则9钉钉回复.txt」保持原有生成方式；逐厂明细见 rule9.csv 与 rule9_roots.csv。全程只读。"])
    write_reply(report, directory / "钉钉回复.txt", month, "规则9实际成本还原核对", tab="规则9汇总")
    return path
