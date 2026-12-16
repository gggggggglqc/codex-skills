"""Human summaries for the structured comparison results. Keep the full evidence files."""
import csv
from collections import Counter

from reporting import Report, decimal, display, status


def factory_report(summary, directory):
    names = {1:"报工关联", 2:"完工量与实际还原", 3:"完工量与成本管理", 4:"完工金额与实际还原",
             5:"完工金额与成本管理", 6:"委外加工费", 7:"倒冲领料量"}
    sources = {"iom_finish":"业务完工", "finance_finish":"财务完工", "cost_root":"实际还原",
               "produce_cost":"成本管理", "iom_take":"库存实发", "mes_take":"MES 申请",
               "finance_outsourcing":"财务委外", "mes_report":"MES 报工关联"}
    filters = " ".join(k+" "+ "、".join(summary[field]) for k,field in
                       (("工厂","factory_codes"),("仓库","warehouse_codes"),("物料","material_codes")) if summary.get(field))
    report = Report(f"{summary['month']} 工厂财务核对", f"{summary['start']} 至 {summary['end_exclusive']}（不含结束日）{filters}。"
                    "按实际选中的规则列示。只合计可比组合，单边不补零。金额按原精度核对，分位差额另列。")
    if summary.get("connection_error"):
        report.add("数据库连接","取数失败",note="无法完成取数，请检查只读连接。")
    for rule in summary["rules"]:
        num = rule["rule"]
        title = f"{num} {names[num]}"
        if rule["state"] == "ERROR":
            report.add(title,"取数失败",note=rule["error_type"]+"，核查该规则的取数与处理记录",detail="summary.json")
            continue
        file = directory / f"rule{num}.csv"
        counts = Counter(rule["counts"])
        with file.open(encoding="utf-8-sig",newline="") as stream:
            rows = list(csv.DictReader(stream))
        both = [r for r in rows if r["status"] in ("MATCH","DIFF")]
        difference = [r for r in both if r["status"] == "DIFF"]
        state = status(len(both),counts["DIFF"],counts["REVIEW"]+counts["LEFT_ONLY"]+counts["RIGHT_ONLY"])
        basis = " / ".join("+".join(sources.get(k,k) for k in rule[f"{side}_sources"]) for side in ("left","right"))
        note = f"可比 {len(both):,} 组，差异 {len(difference):,} 组"
        for key, label in (("LEFT_ONLY","仅左侧"),("RIGHT_ONLY","仅右侧"),("REVIEW","待核")):
            if counts[key]:
                note += f"，{label} {counts[key]:,} 组"
        left = right = delta = None
        if num == 1:
            note += "。报工侧数量来自关联入库，仅核关联"
        elif both and num not in (4,5,6) and len({r["base_unit_code"] for r in both})>1:
            left = right = "多单位分组核对"
        elif both:
            left,right = (sum(decimal(r[col]) for r in both) for col in ("left_value","right_value"))
            delta = left-right
        if num in (4,5,6) and difference:
            note += f"。其中按分仍有差异 {sum(decimal(r['diff_2dp']) != 0 for r in difference):,} 组"
        if difference:
            peak = max(difference,key=lambda r:abs(decimal(r["diff"])))
            note += f"。最大单组差 {display(decimal(peak['diff']))}，{peak['factory_code']} {peak['warehouse_code']} {peak['material_code']}"
        elif state == "待核":
            first = next(r for r in rows if r["status"] != "MATCH")
            note += f"。先查 {first['material_code']} {first['link_id']}"
        report.add(title,state,basis,left,right,delta,note,file.name)
    report.markdown(directory/"核对摘要.md")


def sales_report(month, checks, diffs, out):
    titles = {"S01":"发出商品","S02":"已收货","S03":"拒收","S04":"退货","S05":"采购货损"}
    report = Report(f"{month} 销售日志数量核对","主核对按源单和明细匹配，页面汇总与归期复核另列。不同单位的数量合计仅作勾稽。")
    for r in sorted(checks,key=lambda x:x["check"] != "主核对"):
        rule, label = r["rule"], r["check"]
        basis = {
            "主核对":"FMS / MES" if rule in ("S01","S02") else "FMS / IOM 实收",
            "日志来源详情对页面子单汇总":"FMS 明细 / 页面汇总",
            "IOM 实际正残合计对 MES 页面":"IOM 实收 / MES 页面",
            "FMS 对 IOM 到货量":"FMS / IOM 到货量",
            "理由55到货归期校验":"FMS / 到货日数量",
        }.get(label,label)
        first = next((d for d in diffs if (d["rule"],d["check"]) == (rule,label)),None)
        one_sided = r["fms_only_keys"]+r["business_only_keys"]
        bad = r["quantity_diff_keys"]
        missing = r["missing_key_count"] + r.get("missing_qty_keys",0)
        repeat = r["status"] == "明细键重复待核"
        state = status(r["matched_keys"], bad, one_sided or repeat, missing)
        note = f"数量相符 {r['matched_keys']:,} 组"
        if bad or one_sided:
            note += f"，数量差 {bad} 组，左独有 {r['fms_only_keys']} 组，右独有 {r['business_only_keys']} 组"
        if missing:
            note += f"，关键值缺失 {missing} 组"
        if repeat:
            note += "。需排查来源行重复"
        if first:
            note += "。先查 "+str(first.get("doc") or first.get("material") or "缺失的来源单号")
        a,b = (r[k+"_qty"] if r[k+"_rows"] else None for k in ("fms","business"))
        report.add(rule+" "+titles[rule]+(" · 主核" if label == "主核对" else " · 复核"),state,basis,
                   a,b,r["fms_minus_business"],note,"differences.csv" if first else "results.csv")
    report.add("交易金额、成本及凭证","未执行",note="本次仅核数量，金额及凭证需分别对账。")
    report.markdown(out / "核对摘要.md")


def inventory_report(data, path):
    report = Report(f"{data['month']} 存货余额核对",
                    f"区域 {data['district']}，核算组织 2，账套 5，组织 {data['org']}，账簿 {data['book']}，"
                    f"期间 {data['fiscal_period']}。按汇总值列原差额，逐物料及凭证另核。")
    def add(label,basis,left,right,note,temporary=False):
        delta = left-right if None not in (left,right) else None
        state = "缺数据" if delta is None else "有差异" if delta else "暂核一致" if temporary else "一致"
        report.add(label,state,basis,left,right,delta,note,path.name)
    for row in data["rollforward"]:
        add("收发存"+("数量" if row["metric"]=="qty" else "金额"),"明细期末 / 倒算期末",
            row["closing"],row["calculated_closing"],"按期初＋收入－发出复算。检查调整是否已计入。")
    ending = next(r["closing"] for r in data["rollforward"] if r["metric"] == "amount")
    stock = data["stock_cost"]["closing_amount"]
    add("期末金额","IMC 成本表 / 收发存明细",stock,ending,"有差异先核对计价进度和两表覆盖范围。")
    mode = data.get("ledger_mode","")
    add("1403.01 原材料","IMC 成本表 / 总账净额",stock,data.get("ledger_net"),
        data.get("status") or (mode+"。核算维度为空，借方减贷方。"+("需与余额表查询结果复核。" if "暂算" in mode else "")),
        "暂算" in mode)
    report.add("分组发生额及凭证","未执行",note="分组、成本调整和实际分录需另核。")
    report.markdown(path.with_suffix(".摘要.md"))


def asset_report(data, path):
    scope = data["scope"]
    asset = "original" in data
    temporary = "暂核" in data["finance_basis"]
    report = Report(f"{scope['month']} {'固定资产' if asset else '摊销'}核对",
                    f"账套 {scope['account_set']}，组织 {scope['org_code']}，账簿 {scope['account_book_code']}，"
                    f"期间 {scope['fiscal_period']}，{scope['currency']}。{data['finance_basis']}。只汇总可比维度。")
    def metric(title,rows,keys,source,basis="业务 / 财务"):
        a,b,diff = keys
        comparable = [r for r in rows if all(r.get(k) is not None for k in keys)]
        bad = [r for r in comparable if (decimal(r[diff]) != 0 if asset else abs(decimal(r[diff])) >= decimal("0.005"))]
        pending = len(rows)-len(comparable)
        state = status(len(comparable),len(bad),pending)
        if state == "一致" and temporary:
            state = "暂核一致"
        left,right = (sum(decimal(r[k]) for r in comparable) if comparable else None for k in (a,b))
        note = f"可比 {len(comparable)} 组，差异 {len(bad)} 组，待核 {pending} 组"
        if bad:
            r = max(bad,key=lambda r:abs(decimal(r[diff])))
            anchor = r.get("card") or " ".join(str(v) for v in (r.get("subject_code"),r.get("owner_code") or r.get("accounting_dimension")) if v) or " ".join(map(str,r.get("key") or r.get("cards",())))
            note += f"。最大单组差 {display(decimal(r[diff]))}，{anchor}"
        report.add(title,state,basis,left,right,left-right if comparable else None,note,source)
    if asset:
        for field,name in (("original","原值"),("cumulative","累计折旧")):
            rows = data[field]["owners"]
            for label,keys in (("期初",("business_start","finance_start","opening_difference")),
                               ("发生额",("business_movement","finance_movement","movement_difference")),
                               ("期末",("business_amount","finance_amount","difference"))):
                metric(name+" · "+label,rows,keys,field+".owners")
        metric("当期折旧计提",data["depreciation_compare"],("business_amount","finance_amount","difference"),
               "depreciation_compare","业务 / 计提凭证")
        for col,name in (("debit","借方"),("credit","贷方")):
            metric("财务发生额 · "+name,data["controls"],("voucher_"+col,"finance_"+col,col+"_difference"),"controls","凭证 / 余额表")
        warnings = data["original"]["issues"]
        if warnings:
            report.add("卡片及映射待核","待核",note=f"{len(warnings)} 条提示，先查 {warnings[0].get('card_code','')} {warnings[0]['kind']}",detail="original.issues")
        if not data.get("historical_master_capture"):
            report.add("历史所属","待核",note="按截止日前记录重建，历史所属仍需核验。",detail="original.limitations")
    else:
        metric("普通摊销期末",data["ordinary"],("business","finance","difference"),"ordinary")
        metric("摊销凭证",data["voucher_checks"],("expected","voucher_amount","difference"),"voucher_checks","应摊 / 凭证")
        for mode in sorted({r["mode"] for r in data["special"]}):
            rows = [r for r in data["special"] if r["mode"]==mode]
            if mode == "patent":
                for col,name in (("gross","专利原值"),("amortized","专利累计摊销")):
                    metric(name,rows,(col+"_card",col+"_finance",col+"_difference"),"special")
            else:
                metric("特殊卡片净额",rows,("card_balance","finance_net","difference"),"special")
        if data["unmatched_special_finance"]:
            report.add("特殊科目","待核",note=f"{len(data['unmatched_special_finance'])} 组财务余额未匹配卡片",detail="unmatched_special_finance")
    if data["issues"]:
        issue = data["issues"][0]
        note = issue if isinstance(issue,str) else f"{issue.get('card','')} {issue['issue']}"
        report.add("数据与范围","待核",note=f"{len(data['issues'])} 条提示。{note}",detail="issues")
    report.markdown(path.with_suffix(".摘要.md"))
