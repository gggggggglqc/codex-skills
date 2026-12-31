"""Build Q01–Q21 from side-by-side evidence. Never turn an empty scope into a pass."""
import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal as D

from openpyxl import Workbook

from deliverables import date_stamp, month_label, write_narrative, write_reply
from reporting import Report, NUMBER, decimal, status, style_table
from .compare import GROUPS, AMOUNT, NAME, RULE, CENT

COMMENTS = {705:"备注51-",728:"备注61-",707:"备注56-",706:"备注60-",724:"备注07- 或盘亏出库",
            719:"备注59-",723:"备注03- 或盘盈入库",704:"原因22/23 库存调整",714:"原因22/23 库存调整",
            743:"跨仓调拨出库",741:"跨仓调拨入库",745:"调拨拒收",746:"调拨货损",715:"返修入库"}
IMC_OK = {"金额按分一致", "双方零金额", "金额差异超分"}
IMC_LABELS = {"IMC桶有其他来源或跨组":"同一物料含其他来源或跨组，需拆分",
              "金额差异超分":"金额差超过 0.01 元"}


def read(directory, name):
    with (directory / f"{name}.csv").open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def scoped(row, side, metric):
    missing = "qty" if metric == "quantity" else "cost"
    if not int(row[side+"_rows"]) or row.get(side+"_missing_"+missing) == "True":
        return None
    return decimal(row[side+"_"+metric])


def issue(row, metric):
    if row["category"] != "双方有数据":
        return {"仅IOM规则": "仅库存有记录", "仅FMS":"仅FMS有记录", "仅附件":"范围待核"}.get(row["category"], row["category"])
    a, b = (scoped(row, s, metric) for s in ("iom", "fms"))
    if a is None or b is None:
        return "缺数量" if metric == "quantity" else "缺金额或计价依据"
    if metric == "amount":
        qty = issue(row, "quantity")
        if qty:
            return qty + "，先核数量"
    if abs(a-b) > (CENT if metric == "amount" else 0):
        return "金额差" if metric == "amount" else "数量差"
    return ""


def summarize(rows, metric):
    findings = [(row, issue(row, metric)) for row in rows]
    reasons = Counter(reason for _, reason in findings)
    diff = reasons["数量差" if metric == "quantity" else "金额差"]
    missing = sum(n for k,n in reasons.items() if k.startswith("缺"))
    pending = len(rows)-reasons[""]-diff-missing
    state = status(len(rows), diff, pending, missing)
    both = [r for r, reason in findings if reason in ("", "数量差", "金额差")]
    left = right = delta = None
    if both:
        left, right = (sum(scoped(r, s, metric) for r in both) for s in ("fms","iom"))
        delta = left-right
    if metric == "quantity" and len({r["unit"] for r in both}) > 1:
        left = right = "多单位分组核对"
        delta = None
    return state, len(both), left, right, delta, reasons


def build(directory, month, district, evidence, *, stamp=None):
    from append_project_purchase import append_q21
    wb = Workbook()
    wb.active.title = "核对总览"
    wb.active["A1"] = f"{month} 其他出入库日志核对（Q01–Q20）"
    report = Report(f"{month}  其他出入库日志核对（Q01–Q21）",
                    f"Q01–Q20 数量核生产委外仓和物料仓，成本核区域 {district}、组织 2。Q21 按适用工厂跨区域核对。"
                    "金额单位为元，仅汇总可比组合。单边、缺值和数量不等的成本另列。")
    pages = {
        "编号与来源": (["编号","日志分组","名称","数量口径","核对范围","备注短码或类型"], [10,12,28,23,23,36]),
        "数量核对": (["编号","分组","名称","核对组合数","双方有记录","仅库存","仅FMS","数量不等","可比库存数量","可比FMS数量","FMS－库存","结论","说明"], [9,9,26,14,14,11,11,12,21,21,19,16,40]),
        "成本核对": (["编号","分组","名称","库存组合数","FMS组合数","双方有记录","可比库存金额","可比FMS金额","FMS－库存","等量金额差异数","结论","说明"], [9,9,26,13,13,14,20,20,20,15,16,44]),
        "IMC成本核对": (["编号","分组","名称","非双零一致","双方零金额","可比FMS金额","可比IMC金额","IMC－FMS","待核FMS金额","待核组合数","金额差异数","结论","说明"], [9,9,26,13,13,20,20,19,19,13,13,16,42]),
        "差异明细": (["编号","分组","问题","库存单号","仓库","货主","物料","单位","库存数量","FMS数量","数量差 FMS－库存","库存金额","FMS金额","金额差 FMS－库存"], [9,9,29,27,13,13,26,25,17,17,18,18,18,19]),
        "IMC差异与待核": (["编号","分组","原因","物料","方向","类型","FMS数量","IMC数量","FMS金额","IMC金额","IMC－FMS","涉及分组","IMC明细ID"], [10,10,37,27,12,9,18,18,18,18,18,20,25]),
        "业务勾稽": (["编号","范围","源单数","核对组合数","出库量","正常入库量","拒收量","货损量","期初在途","期末在途","待查组合数","结论"], [9,26,11,14,19,19,15,15,15,15,13,16]),
    }
    for name, (columns, _) in pages.items():
        wb.create_sheet(name).append(columns)
    docs, imc = defaultdict(list), defaultdict(list)
    for r in read(directory, "source_log_key_evidence"):
        docs[r["rule"]].append(r)
    for r in read(directory, "imc_bucket_evidence"):
        imc[r["rule"]].append(r)
    totals = defaultdict(list)
    anomalies = []
    for g in GROUPS:
        rule, name = RULE[g], NAME[g]
        prefix = [rule,str(g),name]
        qty = "实出残品" if g in (705,728,742) else "实入正品＋残品" if g == 715 else "实出正品" if g in GROUPS[:12] else "实入正品"
        wb["编号与来源"].append([*prefix, qty, "数量、集团成本" if g in AMOUNT else "仅数量", COMMENTS.get(g,"")])
        for r in docs[rule]:
            q = issue(r,"quantity") if r["quantity_scope"] == "True" else ""
            a = issue(r,"amount") if r["cost_scope"] == "True" else ""
            if q or a:
                row = [rule,str(g),a or q,*(r[k] for k in ("business_code","warehouse","owner","goods_code","unit"))]
                for metric in ("quantity","amount"):
                    x,y = (scoped(r,s,metric) for s in ("iom","fms"))
                    if metric == "amount" and r["cost_scope"] != "True":
                        x = y = None
                    row.extend([x,y,y-x if x is not None and y is not None else None])
                anomalies.append(row)
        for metric,tab,flag in (("quantity","数量核对","quantity_scope"),("amount","成本核对","cost_scope")):
            if metric == "amount" and g not in AMOUNT:
                continue
            rows = [r for r in docs[rule] if r[flag] == "True"]
            totals[metric].extend(rows)
            state,n,left,right,delta,reasons = summarize(rows,metric)
            only_iom, only_fms = reasons["仅库存有记录"], reasons["仅FMS有记录"]
            both = sum(r["category"] == "双方有数据" for r in rows)
            desc = "，".join(f"{k} {v}" for k,v in reasons.items() if k) or (f"可比 {n} 组" if n else "该范围无记录")
            if metric == "quantity":
                cells = [len(rows),both,only_iom,only_fms,reasons["数量差"],right,left,delta]
            else:
                cells = [both+only_iom,both+only_fms,both,right,left,delta,reasons["金额差"]]
            wb[tab].append([*prefix,*cells,state,desc])
        if g not in AMOUNT:
            continue
        rows = imc[rule]
        counts = Counter(r["status"] for r in rows)
        good = [r for r in rows if r["status"] in IMC_OK]
        held = [r for r in rows if r["status"] not in IMC_OK]
        fms, cost = (sum(decimal(r[k]) for r in good) if good else None for k in ("fms_amount","imc_amount"))
        missing = sum(r["status"] in ("IMC无记录","IMC数量或金额缺失") for r in held)
        state = status(len(rows), counts["金额差异超分"], len(held), missing)
        desc = "，".join(f"{IMC_LABELS.get(k,k)} {v}" for k,v in counts.items() if k not in IMC_OK)
        if not rows and any(r["cost_scope"] == "True" for r in docs[rule]):
            state, desc = "待核", "有成本记录，未找到可比的计价分组"
        wb["IMC成本核对"].append([*prefix,counts["金额按分一致"],counts["双方零金额"],fms,cost,
            cost-fms if good else None,sum(decimal(r["fms_amount"]) for r in held) if held else None,
            len(held),counts["金额差异超分"],state,desc or f"可比 {len(good)} 组"])
        for r in rows:
            if r["status"] in ("金额按分一致","双方零金额"):
                continue
            valid = r["status"] not in ("IMC无记录","IMC数量或金额缺失")
            wb["IMC差异与待核"].append([rule,str(g),IMC_LABELS.get(r["status"],r["status"]),r["goods_code"],
                "入库" if r["direction"] == "1" else "出库", r["imc_type"],decimal(r["fms_qty"]),decimal(r["imc_qty"]) if valid else None,
                decimal(r["fms_amount"]),decimal(r["imc_amount"]) if valid else None,decimal(r["imc_minus_fms"]),r["groups"],r["imc_detail_ids"]])
    anomalies.sort(key=lambda r: -abs(r[-1] or 0))
    for r in anomalies:
        wb["差异明细"].append(r)
    for metric, name, tab in (("quantity","数量","数量核对"),("amount","集团成本 301","成本核对")):
        state,n,left,right,delta,reasons = summarize(totals[metric],metric)
        issues = "，".join(f"{k} {v}" for k,v in reasons.items() if k)
        report.add("Q01–Q20 "+name,state,"FMS / 库存",left,right,delta,
                   f"可比 {n:,} 组。" + (issues+"，见差异明细" if issues else "按单号、仓库、货主、物料和单位逐组比较"),
                   "差异明细" if issues else "分单位数量" if isinstance(left,str) else tab)
    units = defaultdict(list)
    for r in totals["quantity"]:
        units[r["rule"],r["unit"]].append(r)
    if units:
        sheet = wb.create_sheet("分单位数量")
        sheet.append(["编号","分组","名称","单位","可比组合数","库存数量","FMS数量","FMS－库存","结论","未纳入合计的组合数"])
        for (rule,unit), items in sorted(units.items()):
            state, n, left, right, delta, _ = summarize(items, "quantity")
            g = items[0]["group"]
            sheet.append([rule,g,NAME[int(g)],unit,n,right,left,delta,state,len(items)-n])
        style_table(sheet,[10,10,27,26,14,18,18,18,16,20],freeze=2,formats={i:NUMBER for i in (6,7,8)},status_col=9)
    rows = list(wb["IMC成本核对"].values)[1:]
    ok = sum(sum(r[i] for i in (3,4,10)) for r in rows)
    diff, pending = (sum(r[i] for r in rows) for i in (10,9))
    cost, fms = (sum((r[i] or D(0)) for r in rows) if ok else None for i in (6,5))
    unknown = sum(r[11] == "待核" and not r[9] for r in rows)
    report.add("Q01–Q20 计价成本",status(ok,diff,pending+unknown,any(r[11]=="缺数据" for r in rows)),
               "IMC / FMS",cost,fms,cost-fms if ok else None,
               f"可比 {ok:,} 组，超差 {diff} 组，待核 {pending} 组" + (f"。另有 {unknown} 个分组缺计价映射" if unknown else ""),
               "IMC差异与待核" if pending or diff else "IMC成本核对")
    merged = read(directory, "imc_combined_rule_buckets")
    if merged:
        sheet = wb.create_sheet("跨组合计复核")
        sheet.append(["涉及编号","物料","方向","IMC类型","FMS数量","IMC数量","FMS金额","IMC金额","IMC－FMS","IMC明细ID"])
        for r in merged:
            sheet.append([r["groups"],r["goods_code"],"入库" if r["direction"] == "1" else "出库",r["imc_type"],
                          *(decimal(r[k]) for k in ("fms_qty","imc_qty","fms_amount","imc_amount","imc_minus_fms")),r["imc_detail_ids"]])
        style_table(sheet,[21,25,11,13,18,18,19,19,18,29],freeze=2,formats={i:NUMBER for i in range(5,10)})
        left,right = (sum(decimal(r[k]) for r in merged) for k in ("imc_amount","fms_amount"))
        bad = sum(abs(decimal(r["imc_minus_fms"]))>CENT for r in merged)
        report.add("跨组合计复核",status(len(merged),bad),"IMC / FMS",left,right,left-right,
                   f"{len(merged)} 组，首组 {merged[0]['groups']}，{merged[0]['goods_code']}。单组归属待核。","跨组合计复核")
    report.add("Q01–Q20 凭证","未执行",note="需按生效策略复算并核对实际分录，含合推批次。")
    coupling = read(directory,"b_summary")
    for r in coupling:
        code, n, gaps = r["rule"],int(r["keys"]),int(r["differences"])
        state = status(n,pending=gaps)
        wb["业务勾稽"].append([code,r["scope"],int(r["source_orders"]),n,
            *(decimal(r.get(k)) if n else None for k in ("out","received","rejected","damage","opening_transit","closing_transit")),gaps,state])
        if code != "B02" or r["scope"] == "完整追溯样本":
            label = {"B01":"报残","B02":"调拨","B03":"维修"}[code]
            report.add(f"{code} {label}",state,"核对组合 / 已配对",n,n-gaps,gaps,
                       "包含期初期末在途、拒收及货损" if code == "B02" else "按来源单、仓库、货主、物料、单位配对", "业务勾稽")
    if not any(r["rule"] == "B02" for r in coupling):
        report.add("B02 调拨","无可比记录",note="当期未提取到调拨链路",detail="业务勾稽")
    append_q21(wb,evidence,month,report)
    if not any(evidence[k] for k in ("documents","imc_materials","vouchers")):
        report.add("Q21 项目组自采","无可比记录",note="本批库存、FMS、IMC 及日志凭证关联均无记录。",detail="Q21明细")
    coverage = directory / "group_coverage.json"
    if not coverage.exists():
        report.add("分组覆盖","缺数据",note="缺当期 FMS 全量分组清单，无法判断是否有清单外业务。")
    else:
        for r in json.loads(coverage.read_text(encoding="utf-8")):
            g = int(r["psi_group_type"])
            if g not in GROUPS and g != 711:
                action = "另按分组发生额及凭证核对成本调整" if g in (734,735,736) else "补核来源和生效的分组映射"
                report.add(f"分组 {g}","未执行","FMS 日志条数",r["log_count"],note=action)
    for name,(columns,widths) in pages.items():
        numeric = [i+1 for i,h in enumerate(columns) if any(s in h for s in ("数量","金额","－","在途","入库量","出库量","拒收量","货损量")) and not h.endswith("数")]
        style_table(wb[name], widths, freeze=2, formats={i:NUMBER for i in numeric},
                    status_col=columns.index("结论")+1 if "结论" in columns else None, height=38 if "结论" in columns else 24)
    report.excel(wb["核对总览"])
    report.markdown(directory/"核对摘要.md")
    effective = date_stamp(None, stamp)
    meta = [("账期", month_label(month)), ("区域", str(district)),
            ("核对范围", "Q01–Q20 其他出入库及 Q21 项目组自采，按单号、仓库、货主、物料和单位逐组核对"),
            ("报告日期", f"{effective[:4]}-{effective[4:6]}-{effective[6:]}")]
    attention = [f"- {row[0]}（{row[1]}）：{row[6] or row[2]}" for row in report.ordered()
                 if row[1] not in ("一致", "暂核一致", "无可比记录")]
    sections = [("需关注项", attention)] if attention else None
    write_narrative(report, directory/"核对报告.md", meta=meta, sections=sections)
    write_reply(report, directory/"钉钉回复.txt", month, "其他出入库日志", tab="核对总览")
    return wb
