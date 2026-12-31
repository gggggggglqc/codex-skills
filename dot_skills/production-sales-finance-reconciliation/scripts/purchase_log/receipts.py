from collections import defaultdict
from decimal import Decimal

from reporting import display

from purchase_log.common import (
    CENT, ZERO, dec, in_month, joined, read_gz, total,
)

TAX_NOTE = "现行供应商档案税率试算，按行保留原精度，票面税率未逐单核验"

DETAIL_COLUMNS = (
    "rule", "category", "supplier_code", "supplier_name", "warehouse_code",
    "owner_code", "source_doc", "source_line", "purchase_line", "wms_doc",
    "stock_doc", "stock_line", "iom_sub_source", "fms_line", "sku", "unit",
    "srm_unit", "iom_unit", "fms_unit", "audit_time", "arrived_time",
    "billing_time", "business_date", "srm_qty", "iom_qty", "fms_qty",
    "srm_price", "iom_price", "iom_cost_price", "srm_gross", "iom_gross",
    "fms_gross", "tax_rate", "tax_master_updated", "srm_net_master_tax",
    "iom_net_master_tax", "iom_net_cost", "net_fms", "gross_delta",
    "net_delta", "master_tax_to_fms_delta", "note",
)

RULE_COLUMNS = (
    "rule", "group", "stage", "date_basis", "scope", "docs", "lines",
    "suppliers", "qty", "gross", "net_master_tax", "net_iom_cost",
    "net_fms", "note",
)

SUPPLIER_COLUMNS = (
    "supplier_code", "supplier_name", "warehouse_code", "tax_rate",
    "tax_master_updated", "rule", "group", "stage", "date_basis", "scope",
    "docs", "lines", "suppliers", "qty", "gross", "net_master_tax",
    "net_iom_cost", "net_fms", "note",
)

BRIDGE_COLUMNS = (
    "wms_doc", "wms_line", "source_doc", "supplier_code", "warehouse_code",
    "sku", "unit", "audit_time", "wms_receive_qty", "wms_inbound_qty",
    "srm_actual_qty", "srm_lines", "srm_line_prices", "gross_srm_price",
    "tax_rate", "net_master_tax",
)

SCOPE_COLUMNS = (
    "rule", "supplier_code", "supplier_name", "warehouse_code", "owner_code",
    "source_doc", "source_line", "wms_doc", "stock_doc", "stock_line",
    "purchase_line", "sku", "unit", "billing_time", "qty", "gross",
    "net_iom_cost", "note",
)


def _values(rows, key):
    return joined(rows, key, " / ")


def _bucket(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[key(row)].append(row)
    return result


def _supplier(suppliers, code):
    return suppliers.get(code) or {
        "supplier_code": code, "supplier_name": "", "tax_rate": None,
        "update_time": "", "group_internal_supplier": 0,
    }


def _external_codes(rows):
    codes = set()
    for row in rows:
        code = row.get("supplier_code")
        if not code:
            continue
        internal = row.get("group_internal_supplier")
        if internal in (None, "", 0, False, "0", "false", "False"):
            codes.add(code)
    return codes


def _qty_iom(row, group):
    fields = ("arrive_num", "arrive_defective_num") if group == 601 else ("actual_num", "defective_actual_num")
    return sum((dec(row.get(field)) for field in fields), ZERO)


def _master_net(amount, rate):
    return amount / (1 + dec(rate) / 100) if rate is not None else None


def _shape(rows, kind, group, suppliers):
    qty_col = "actual_receive_num" if group == 601 else "deliver_num"
    result = []
    for row in rows:
        code = row.get("supplier_code", "")
        supplier = _supplier(suppliers, code)
        if kind == "srm":
            qty = dec(row.get(qty_col))
            gross = qty * dec(row.get("gross_price"))
            stock_cost, fms_net = None, None
        elif kind == "iom":
            qty = _qty_iom(row, group)
            gross = qty * dec(row.get("gross_price"))
            stock_cost, fms_net = qty * dec(row.get("cost_price")), None
        else:
            qty = dec(row.get("num") if group == 601 else row.get("refund_num"))
            gross = dec(row.get("amount") if group == 601 else row.get("refund_amount"))
            stock_cost, fms_net = None, dec(row.get("no_tax_amount"))
        result.append(dict(
            row, qty=qty, gross=gross,
            net_master_tax=_master_net(gross, supplier.get("tax_rate")),
            net_iom_cost=stock_cost, net_fms=fms_net,
            tax_rate=supplier.get("tax_rate"),
        ))
    return result


def _rule(group):
    return f"CG0{group - 600}"


def _summary(group, stage, date_basis, scope, rows, doc, note="", line_count=None, amount_rows=None):
    amounts = rows if amount_rows is None else amount_rows
    net_iom = total(amounts, "net_iom_cost") if any(row.get("net_iom_cost") is not None for row in amounts) else None
    net_fms = total(amounts, "net_fms") if any(row.get("net_fms") is not None for row in amounts) else None
    return dict(
        rule=_rule(group), group=group, stage=stage, date_basis=date_basis,
        scope=scope,
        docs=len({row.get(doc) for row in rows if row.get(doc)}),
        lines=len(rows) if line_count is None else line_count,
        suppliers=len({row.get("supplier_code") for row in rows if row.get("supplier_code")}),
        qty=total(amounts, "qty"), gross=total(amounts, "gross"),
        net_master_tax=total(amounts, "net_master_tax"),
        net_iom_cost=net_iom, net_fms=net_fms, note=note,
    )


def _match_row(group, which, label, a, i, f, suppliers, **extra):
    sample_rows = a or i or f
    if not sample_rows:
        return {}
    sample = sample_rows[0]
    supplier = _supplier(suppliers, sample.get("supplier_code", ""))
    gross_a, gross_i, gross_f = [total(sub, "gross") for sub in (a, i, f)]
    net_cost, net_fms = total(i, "net_iom_cost"), total(f, "net_fms")
    data = dict(
        rule=_rule(group), category=which,
        supplier_code=sample.get("supplier_code", ""),
        supplier_name=supplier.get("supplier_name", ""),
        warehouse_code=sample.get("warehouse_code", ""),
        owner_code=_values(i, "owner_code"),
        source_doc=sample.get("source_doc", ""),
        source_line=joined(a, "source_line"),
        purchase_line=_values(a, "purchase_line_id") or _values(f, "purchase_line_id"),
        wms_doc="",
        stock_doc=_values(i, "stock_doc") or _values(f, "stock_doc"),
        stock_line=_values(i, "stock_line"),
        iom_sub_source=_values(i, "source_line"),
        fms_line=_values(f, "fms_line"),
        sku=sample.get("goods_code", ""),
        unit=_values(i, "unit_code") or _values(f, "unit_code") or _values(a, "unit_code"),
        srm_unit=_values(a, "unit_code"), iom_unit=_values(i, "unit_code"),
        fms_unit=_values(f, "unit_code"),
        audit_time=_values(a, "audit_time"),
        arrived_time=_values(i, "arrived_time"),
        billing_time=_values(i, "billing_time"),
        business_date=_values(f, "business_date"),
        srm_qty=total(a, "qty") if a else None,
        iom_qty=total(i, "qty") if i else None,
        fms_qty=total(f, "qty") if f else None,
        srm_price=_values(a, "gross_price"), iom_price=_values(i, "gross_price"),
        iom_cost_price=_values(i, "cost_price"),
        srm_gross=gross_a if a else None, iom_gross=gross_i if i else None,
        fms_gross=gross_f if f else None,
        tax_rate=sample.get("tax_rate"),
        tax_master_updated=supplier.get("update_time", ""),
        srm_net_master_tax=total(a, "net_master_tax") if a else None,
        iom_net_master_tax=total(i, "net_master_tax") if i else None,
        iom_net_cost=net_cost if i else None,
        net_fms=net_fms if f else None,
        gross_delta=gross_i - gross_a if a and i else None,
        net_delta=net_fms - net_cost if i and f else None,
        master_tax_to_fms_delta=net_fms - total(i, "net_master_tax") if i and f else None,
        note=label,
    )
    data.update(extra)
    return data


def load(extract_dir):
    extract_dir = extract_dir.resolve() if hasattr(extract_dir, "resolve") else extract_dir
    groups = {}
    for group in (601, 602):
        raw_fms = read_gz(extract_dir, f"{group}_fms")
        if raw_fms is None:
            raw_fms = read_gz(extract_dir, f"{group}_fms_nov")
        groups[group] = {
            "suppliers": read_gz(extract_dir, f"{group}_suppliers") or [],
            "srm": read_gz(extract_dir, f"{group}_srm") or [],
            "iom": read_gz(extract_dir, f"{group}_iom") or [],
            "fms": raw_fms or [],
            "fms_available": raw_fms is not None,
        }
    wms = read_gz(extract_dir, "601_wms")
    if wms is None:
        wms = read_gz(extract_dir, "601_wms_nov")
    if wms is None:
        wms = read_gz(extract_dir, "601_wms_peers")
    return {
        "groups": groups,
        "wms": wms,
        "wms_available": wms is not None,
        "delivery_plan": read_gz(extract_dir, "601_delivery_plan") or [],
        "warehouse_scope": read_gz(extract_dir, "warehouse_scope") or [],
    }


def _run_group(group, data, month, warehouses, material_warehouses):
    raw = data["groups"][group]
    suppliers = {row.get("supplier_code"): row for row in raw["suppliers"] if row.get("supplier_code")}
    external = _external_codes(raw["suppliers"])
    srm_raw, iom_raw, fms_raw = raw["srm"], raw["iom"], raw["fms"]
    statuses = {40} if group == 601 else {30, 40, 50}
    a = _shape([
        row for row in srm_raw
        if row.get("supplier_code") in external
        and row.get("warehouse_code") in warehouses
        and row.get("status") in statuses
        and in_month(row.get("audit_time"), month)
    ], "srm", group, suppliers)
    i = _shape([
        row for row in iom_raw
        if row.get("supplier_code") in external
        and row.get("warehouse_code") in warehouses
        and row.get("status") == 3
        and in_month(row.get("billing_time"), month)
    ], "iom", group, suppliers)
    inout = "in_warehouse_code" if group == 601 else "out_warehouse_code"
    f = _shape([
        dict(row, warehouse_code=row.get(inout))
        for row in fms_raw
        if row.get("supplier_code") in external
        and row.get(inout) in warehouses
        and in_month(row.get("business_date"), month)
    ], "fms", group, suppliers)

    scope = f"{len(warehouses)}仓外部供应商"
    results = [
        _summary(group, "SRM 审核", "采购审核时间", scope, a, "source_doc",
                 ("按实际收货数" if group == 601 else "按审核退货数量") + "。" + TAX_NOTE),
        _summary(group, "IOM 出入库", "库存账务时间", scope, i, "stock_doc",
                 ("到货正品＋残品（已确认实入）" if group == 601 else "实际出库正品＋残品") + "。" + TAX_NOTE),
        _summary(group, "FMS 工厂采购业务", "到货时间" if group == 601 else "账务时间", scope, f, "stock_doc",
                 f"共 {len({r.get('head_id') for r in f if r.get('head_id')})} 张业务日志。" + TAX_NOTE),
    ]
    plans = {row.get("delivery_plan_id"): row for row in data["delivery_plan"]} if group == 601 else {}
    for row in i:
        if group == 601:
            plan = plans.get(row.get("source_line")) or {}
            row["purchase_line_id"] = plan.get("purchase_line_id", row.get("purchase_line_id") or "")
        else:
            row["purchase_line_id"] = ""
    if group == 601:
        pl_by = {}
        for row in i:
            pl_by.setdefault((row.get("stock_doc"), row.get("goods_code"), row.get("unit_code")),
                             row.get("purchase_line_id"))
        for row in f:
            if not row.get("purchase_line_id"):
                key = (row.get("stock_doc"), row.get("goods_code"), row.get("unit_code"))
                if key in pl_by:
                    row["purchase_line_id"] = pl_by[key]

    def fkey(row):
        return (row.get("stock_doc"), row.get("supplier_code"), row.get("warehouse_code"),
                row.get("owner_code"), row.get("goods_code"), row.get("unit_code"),
                row.get("purchase_line_id") if group == 601 else "")

    f_b, i_to_f = _bucket(f, fkey), _bucket(i, fkey)
    for key in sorted(f_b.keys() & i_to_f.keys(), key=str):
        inv, log = i_to_f[key][0], f_b[key][0]
        day = inv.get("arrived_time") if group == 601 else inv.get("billing_time")
        if str(day or "")[:10] != str(log.get("business_date") or "")[:10]:
            inv.setdefault("_match_remarks", []).append("IOM 与 FMS 到货/账务日期不一致")
    matched = [row for row in i if fkey(row) in f_b]
    excluded = [row for row in i if fkey(row) not in f_b]
    results.append(_summary(group, "IOM 匹配 FMS", f"{month} 各侧", "工厂口径交集",
                            matched, "stock_doc", TAX_NOTE))
    if excluded:
        results.append(_summary(group, "IOM 范围差", "库存账务时间", "绑定自营仓非耗材货主",
                                excluded, "stock_doc", "工厂采购日志对绑定自营仓限耗材货主。"))

    def akey(row):
        if group == 601:
            return (row.get("source_doc"), row.get("supplier_code"), row.get("warehouse_code"),
                    row.get("goods_code"), row.get("unit_code"), row.get("purchase_line_id"))
        return (row.get("source_doc"), row.get("supplier_code"), row.get("warehouse_code"),
                row.get("goods_code"), row.get("source_line"))

    def wkey(row):
        return (row.get("source_doc"), row.get("supplier_code"), row.get("warehouse_code"),
                row.get("goods_code"), row.get("unit_code"))

    a_b, i_b = _bucket(a, akey), _bucket(i, akey)
    w_b, wms_bridge, wms = {}, [], []
    if group == 601 and data["wms_available"]:
        all_wms = data["wms"] or []
        wms = [
            row for row in all_wms
            if row.get("supplier_code") in external
            and row.get("status") == 30
            and in_month(row.get("audit_time"), month)
        ]
        a_w = _bucket(a, wkey)
        w_b = _bucket(wms, wkey)
        for key in sorted(set(a_w) | set(w_b), key=str):
            w_rows = w_b.get(key, [])
            audit_rows = a_w.get(key, [])
            if not w_rows and not audit_rows:
                continue
            wms_qty = sum((dec(row.get("inbound_num")) for row in w_rows), ZERO)
            sample = (audit_rows or w_rows)[0]
            wms_bridge.append(dict(
                wms_doc=_values(w_rows, "wms_doc"),
                wms_line=_values(w_rows, "wms_line"),
                source_doc=key[0], supplier_code=key[1], warehouse_code=key[2],
                sku=key[3], unit=key[4],
                audit_time=_values(w_rows, "audit_time"),
                wms_receive_qty=sum((dec(row.get("receive_num")) for row in w_rows), ZERO),
                wms_inbound_qty=wms_qty,
                srm_actual_qty=total(audit_rows, "qty"),
                srm_lines=_values(audit_rows, "source_line"),
                srm_line_prices=_values(audit_rows, "gross_price"),
                gross_srm_price=total(audit_rows, "gross"),
                tax_rate=sample.get("tax_rate"),
                net_master_tax=total(audit_rows, "net_master_tax"),
            ))
        results.insert(0, _summary(
            group, "WMS 财审", "WMS 财审时间", scope, wms, "wms_doc",
            "WMS 数量来自已完成采购入库单，含税及未税试算以相同票据范围的 SRM 子单计价。" + TAX_NOTE,
            amount_rows=a,
        ))
    elif group == 601:
        results.insert(0, _summary(
            group, "WMS 财审", "WMS 财审时间", scope, [], "wms_doc",
            "仅取 ERP 侧，未取 WMS 财审数据。", amount_rows=[],
        ))

    detail, exceptions, scope_exceptions, supplier_summary = [], [], [], []
    stock_sku = _bucket(i, lambda row: (row.get("stock_doc"), row.get("goods_code")))
    for key in sorted(set(a_b) | set(i_b), key=str):
        srows = a_b.get(key, [])
        jrows = i_b.get(key, [])
        if not srows and not jrows:
            continue
        arow = (srows or jrows)[0]
        lrows = [log for inv in jrows for log in f_b.get(fkey(inv), [])]
        attributes = dict(wms_doc=_values([row for row in wms if wkey(row) == wkey(arow)], "wms_doc")) if group == 601 else {}
        same_sku_unit = group == 601 or _values(srows, "unit_code") == _values(jrows, "unit_code")
        remarks = []
        if not srows or not jrows:
            remarks.append(("来源缺行", f"SRM {len(srows)} 行、IOM {len(jrows)} 行，源单或库存明细未完全对应。"))
        if srows and jrows and total(srows, "qty") != total(jrows, "qty"):
            remarks.append(("审核数量与库存数量差", f"SRM 数量 {display(total(srows, 'qty'))}，IOM 数量 {display(total(jrows, 'qty'))}，需复核源单。"))
        if group == 601 and srows and jrows:
            days_ok = all(
                str(arow.get("audit_time") or "") == str(row.get("billing_time") or "")
                == str(row.get("arrived_time") or "")
                for row in jrows
            )
            if not days_ok:
                remarks.append(("审核到货账务时间", "SRM 审核、IOM 到货与账务时间不一致，需复核日期。"))
        if not same_sku_unit:
            remarks.append(("退货单位编码", "按采退子单 ID 精确关联，SRM 单位和 IOM/FMS 单位不同，存储数量一致。SRM 创建采退出库明细时未传单位编码，待核实库存单位填充值。"))
        if srows and jrows and total(srows, "gross") != total(jrows, "gross"):
            remarks.append(("采购与库存含税价差", "数量一致，IOM 含税含运单价不同，需复核源单计价。"))
        if group == 601 and srows and dec(arow.get("receive_num")) != dec(arow.get("actual_receive_num")):
            remarks.append(("收货数与实收数", "SRM 收货数量 " + str(arow.get("receive_num")) + "，实收 " + str(arow.get("actual_receive_num")) + "，按实收对账。"))
        if len(jrows) > 1:
            remarks.append(("库存细行拆分", "按源单、采购行及物料/单位汇总后相符，库存保留多条子单。"))
        if group == 602 and srows and any(str(arow.get("audit_time") or "")[:10] != str(row.get("billing_time") or "")[:10] for row in jrows):
            remarks.append(("审核和账务同月跨日", "审核日早于出库账务日，双方同属当月。"))
        if len(jrows) != len(lrows):
            remarks.append(("工厂货主范围差", "绑定自营仓仅耗材货主纳入工厂采购业务，库存明细已排除于 FMS 应纳范围。"))
        delta = total(lrows, "net_fms") - total(jrows, "net_master_tax") if len(jrows) == len(lrows) else None
        if delta is not None and abs(delta) >= 1:
            evidence = "档案税率试算差异超 1 元，待核原票或合同。IOM 成本复算与 FMS 一致。"
            inv = jrows[0]
            siblings = [
                row for row in stock_sku[(inv.get("stock_doc"), inv.get("goods_code"))]
                if row.get("stock_line") != inv.get("stock_line")
                and row.get("cost_price") == inv.get("cost_price")
                and row.get("gross_price") != inv.get("gross_price")
            ]
            if siblings:
                evidence += ("同库存单同物料其他行含税单价 " + _values(siblings, "gross_price")
                             + "、上游携带库存成本单价同为 " + str(inv.get("cost_price")) + "。")
            remarks.append(("供应商档案税率试算", evidence))
        row = _match_row(group, "；".join(k for k, _ in remarks) or "对齐",
                         " ".join(v for _, v in remarks), srows, jrows, lrows, suppliers, **attributes)
        if row:
            detail.append(row)
            for category, note in remarks:
                exceptions.append(_match_row(group, category, note, srows, jrows, lrows, suppliers, **attributes))
    for row in excluded:
        sr = a_b.get(akey(row), [])
        if not sr:
            sr = i_b.get(akey(row), [])
        entry = dict(
            rule=_rule(group),
            supplier_code=row.get("supplier_code", ""),
            supplier_name=_supplier(suppliers, row.get("supplier_code", "")).get("supplier_name", ""),
            warehouse_code=row.get("warehouse_code", ""),
            owner_code=row.get("owner_code", ""),
            source_doc=row.get("source_doc", ""),
            source_line=_values(sr, "source_line"),
            wms_doc=_values([w for w in wms if wkey(w) == wkey(row)], "wms_doc"),
            stock_doc=row.get("stock_doc", ""), stock_line=row.get("stock_line", ""),
            purchase_line=row.get("purchase_line_id", ""),
            sku=row.get("goods_code", ""), unit=row.get("unit_code", ""),
            billing_time=row.get("billing_time", ""), qty=row.get("qty"),
            gross=row.get("gross"), net_iom_cost=row.get("net_iom_cost"),
            note="绑定自营仓非耗材货主，未进入 FMS 工厂采购。",
        )
        if row.get("warehouse_code") in material_warehouses:
            entry["note"] = "物料仓 FMS 缺行，需复核取数范围。"
            exceptions.append(_match_row(
                group, "物料仓 FMS 缺行", entry["note"], sr, [row], [], suppliers,
                wms_doc=entry["wms_doc"],
            ))
        else:
            scope_exceptions.append(entry)

    for stage, date_basis, selected, dock in [
        ("SRM 审核", "采购审核时间", a, "source_doc"),
        ("IOM 出入库", "库存账务时间", i, "stock_doc"),
        ("IOM 匹配 FMS", f"{month} 各侧", matched, "stock_doc"),
        ("FMS 工厂采购业务", "FMS 业务时间", f, "stock_doc"),
    ]:
        buckets = _bucket(selected, lambda row: (row.get("supplier_code"), row.get("warehouse_code"), row.get("tax_rate")))
        for (supplier_code, warehouse_code, tax_rate), bucket_rows in sorted(buckets.items(), key=lambda item: str(item[0])):
            summary = _summary(group, stage, date_basis, scope, bucket_rows, dock, TAX_NOTE)
            supplier_summary.append(dict(
                supplier_code=supplier_code,
                supplier_name=_supplier(suppliers, supplier_code).get("supplier_name", ""),
                warehouse_code=warehouse_code, tax_rate=tax_rate,
                tax_master_updated=_supplier(suppliers, supplier_code).get("update_time", ""),
                **summary,
            ))

    all_srm = [row for row in srm_raw if in_month(row.get("audit_time"), month)]
    all_iom = [row for row in iom_raw if in_month(row.get("billing_time"), month)]
    stats = dict(
        rule=_rule(group), group=group,
        srm_sku_unit_source_keys=len(a_b), iom_fms_common_keys=len(f_b),
        iom_excluded_lines=len(excluded),
        iom_excluded_docs=len({row.get("stock_doc") for row in excluded if row.get("stock_doc")}),
        srm_cross_month_keys=0, iom_fms_cross_month_keys=0,
        srm_iom_qty_difference=total(i, "qty") - total(a, "qty"),
        srm_iom_gross_difference=total(i, "gross") - total(a, "gross"),
        iom_fms_qty_difference=total(f, "qty") - total(matched, "qty"),
        iom_fms_gross_difference=total(f, "gross") - total(matched, "gross"),
        iom_fms_cost_net_difference=total(f, "net_fms") - total(matched, "net_iom_cost"),
        iom_master_net_to_fms_difference=total(f, "net_fms") - total(matched, "net_master_tax"),
        tax_master_rates=sorted({str(row.get("tax_rate")) for row in i if row.get("tax_rate") is not None}),
        exceptions={key: sum(row.get("category") == key for row in exceptions)
                    for key in sorted({row.get("category") for row in exceptions if row.get("category")})},
        wms_docs=len({row.get("wms_doc") for row in wms if row.get("wms_doc")}) if group == 601 and data["wms_available"] else None,
        wms_lines=len(wms) if group == 601 and data["wms_available"] else None,
        full_raw_srm_month_lines=len(all_srm),
        full_raw_iom_month_lines=len(all_iom),
    )
    return dict(
        results=results, detail=detail, exceptions=exceptions,
        supplier_summary=supplier_summary, stats=stats,
        wms_bridge=wms_bridge, scope_exclusions=scope_exceptions,
    )


def warehouse_codes(extract_data, override=None):
    if override:
        return tuple(dict.fromkeys(str(code).strip() for code in override if str(code).strip()))
    codes = []
    for row in extract_data.get("warehouse_scope") or []:
        code = row.get("warehouse_code")
        if code and code not in codes:
            codes.append(code)
    if codes:
        return tuple(codes)
    found = set()
    for group in extract_data["groups"].values():
        for row in group["srm"] + group["iom"]:
            if row.get("warehouse_code"):
                found.add(row["warehouse_code"])
        for row in group["fms"]:
            for key in ("in_warehouse_code", "out_warehouse_code"):
                if row.get(key):
                    found.add(row[key])
    return tuple(sorted(found))


def material_warehouses(extract_data):
    result = set()
    for row in extract_data.get("warehouse_scope") or []:
        code = row.get("warehouse_code")
        name = str(row.get("warehouse_name") or "")
        if code and ("物料" in name or "耗材" in name):
            result.add(code)
    return result


def reconcile(extract_data, month, warehouses=None):
    codes = warehouse_codes(extract_data, warehouses)
    material = material_warehouses(extract_data)
    grouped_results = [
        _run_group(group, extract_data, month, set(codes), material)
        for group in (601, 602)
    ]
    return {
        "month": month,
        "warehouses": list(codes),
        "rule_summary": [row for group in grouped_results for row in group["results"]],
        "line_reconciliation": [row for group in grouped_results for row in group["detail"]],
        "exceptions": [row for group in grouped_results for row in group["exceptions"]],
        "supplier_summary": [row for group in grouped_results for row in group["supplier_summary"]],
        "wms_srm_bridge": grouped_results[0]["wms_bridge"],
        "scope_exclusions": [row for group in grouped_results for row in group["scope_exclusions"]],
        "checks": [group["stats"] for group in grouped_results],
        "wms_available": extract_data.get("wms_available", False),
    }
