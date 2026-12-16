import csv
import gzip
import json
from collections import Counter, defaultdict
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

GROUPS = (705,728,742,743,730,707,704,724,732,729,733,706,746,745,741,715,719,714,723,740)
NAMES = ("报损出库","生产报废","残品维修出库","调拨出库","发货领用","集团领用出库","库存调整出库",
         "盘亏出库","生产领用","售后领用","行政领用","样品领用出库","生产销售发货-拒收退货",
         "调拨拒收入库","调拨入库","返修入库","供应商赠品入库","库存调整入库","盘盈入库单","维修入库")
ENUMS = ("FACTORY_DAMAGED_OUT_STOCK","PRODUCTION_SCRAP_OUT_STOCK","FACTORY_SCRAPPED_REPAIR_OUT_STOCK",
 "FACTORY_ALLOCATION_OUT_STOCK","DELIVERY_COLLECTION_OUT_STOCK","GROUP_USE_OUT_STOCK","INVENTORY_ADJUSTMENT_OUT_STOCK",
 "FACTORY_INVENTORY_LOSS_OUT_STOCK","PRODUCTION_COLLECTION_OUT_STOCK","AFTER_SALES_COLLECTION_OUT_STOCK",
 "ADMINISTRATION_COLLECTION_OUT_STOCK","FACTORY_SAMPLE_COLLECTION_OUT_STOCK","FACTORY_SALE_DELIVERY_REJECT_IN_STOCK",
 "FACTORY_ALLOCATE_REJECT_IN_STOCK","FACTORY_ALLOCATION_IN_STOCK","REPAIR_IN_STOCK",
 "PRODUCTION_LINE_RETURNS_IN_STOCK","FACTORY_ADJUST_INVENTORY_IN_STOCK","FACTORY_INVENTORY_SURPLUS_IN_STOCK","FACTORY_REPAIR_IN_STOCK")
RULE = dict(zip(GROUPS, (f"Q{i:02}" for i in range(1,21))))
NAME = dict(zip(GROUPS, NAMES))
AMOUNT = set(GROUPS) - {742,719,740}
INBOUND = set(GROUPS[12:])
CONFIG_GROUP = dict(zip(ENUMS, GROUPS))
PRECISION = D("0.000001")
CENT = D(".01")


def load(name):
    return json.loads((OUT/f"{name}.json").read_text(encoding="utf-8"))


def stream(name):
    raw_path = OUT/f"{name}.json"
    opener, path = (open,raw_path) if raw_path.exists() else (gzip.open,raw_path.with_suffix(".json.gz"))
    with opener(path,"rt",encoding="utf-8") as stream:
        buffer, offset = stream.read(1024*1024), 1
        decoder = json.JSONDecoder()
        while True:
            while offset < len(buffer) and buffer[offset] in " \n\r\t,":
                offset += 1
            if offset < len(buffer) and buffer[offset] == "]":
                return
            try:
                obj, offset = decoder.raw_decode(buffer, offset)
            except json.JSONDecodeError:
                more = stream.read(1024*1024)
                if not more:
                    raise
                buffer, offset = buffer[offset:] + more, 0
            else:
                yield obj


def write(name, rows):
    if not rows:
        (OUT/f"{name}.csv").write_text("", encoding="utf-8-sig")
        return
    with (OUT/f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as output:
        cols = list(dict.fromkeys(col for row in rows for col in row))
        writer = csv.DictWriter(output, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)


def num(value):
    return D(value or 0)


def workbook_fit(cfg, row):
    g = CONFIG_GROUP[cfg["psi_group_type"]]
    if g == 705 and row["order_type"] != 14:
        return False
    if g in (707,706,719) and row["reason"] != 0:
        return False
    if g in (704,714) and row["reason"] != 22:
        return False
    return True


def config_fit(cfg, row):
    prefix = (row["comments"] or "").replace(" ", "").replace("\t", "")[:2]
    return ((cfg["stock_reason"] == -1 or cfg["stock_reason"] == row["reason"])
            and (not cfg["stock_remark"] or cfg["stock_remark"] == prefix)
            and (not cfg["exclude_stock_remark"] or cfg["exclude_stock_remark"] != prefix)
            and (not cfg["owner_codes"] or row["owner_code"] in cfg["owner_codes"].split(","))
            and row["owner_code"] not in (cfg["exclude_owner_codes"] or "").split(",")
            and (not cfg["status"] or str(row["status"]) in cfg["status"].split(",")))


def calc_wh(row, group):
    actual = row["warehouse_code"]
    if row["source_warehouse_code"] is None and row["target_warehouse_code"] is None:
        return actual
    return row["source_warehouse_code"] if group not in INBOUND or group == 745 else row["target_warehouse_code"]


def material_warehouse(w):
    return "生产委外仓" in w["warehouse_name"] or "物料仓" in w["warehouse_name"]


def is_same(row):
    return row["source_warehouse_code"] is not None and row["source_warehouse_code"] == row["target_warehouse_code"]


def imc_type(row):
    order = row["order_type"]
    if order == 1:
        return 55 if row["in_out_type"] == 1 else 160
    if order == 2:
        return 25 if row["warehouse_code"] == row["allocation_warehouse"] else 20
    if order == 16:
        return 130 if row["warehouse_code"] == row["allocation_warehouse"] else 125
    return {7:40,19:60,12:135,14:150}.get(order)


def source_bucket(row):
    return ("",row["goods_code"],row["in_out_type"],imc_type(row),row["reason"] if row["order_type"] == 1 else None)


def add(store, key, row, quantity=None, amount=None):
    value = store.setdefault(key, {"num":D(0),"amount":D(0),"rows":0,"ids":[]})
    value["num"] += quantity if quantity is not None else num(row["actual_num"])+num(row["defective_actual_num"])
    value["amount"] += amount if amount is not None else (
        (num(row["actual_num"])+num(row["defective_actual_num"]))*num(row["cost_price"])
    ).quantize(PRECISION,rounding=ROUND_HALF_UP)
    value["rows"] += 1
    value["ids"].append(row["detail_id"])


def match():
    whs = {row["warehouse_code"]:row for row in load("warehouses")}
    quantity_warehouses = {code for code,row in whs.items() if material_warehouse(row)}
    imc_warehouses = {code for code,row in whs.items() if row["district"] == DISTRICT and row["accounting_organization"] == 2}
    owners = load("owner")
    consumable_owners = {r["code"] for r in owners if r["name"] == "耗材"}
    sample_owners = {r["code"] for r in owners if r["name"] == "样品"}
    factory_bound = {row["warehouse_code"] for row in load("factory_warehouse")}
    configs = defaultdict(list)
    for cfg in load("configs"):
        if cfg["psi_group_type"] in CONFIG_GROUP:
            configs[cfg["stock_order_type"],cfg["in_out_type"]].append(cfg)
    assert len(CONFIG_GROUP) == len({c["psi_group_type"] for configs in configs.values() for c in configs})
    fms = {}
    fms_log_docs = set()
    for row in load("fms"):
        g = row["psi_group_type"]
        wh = row["in_stock_warehouse_code"] if g in INBOUND else row["out_stock_warehouse_code"]
        key = (g,row["business_code"],wh,row["owner_code"],row["code"],row["unit_code"] or "")
        add(fms,key,row,num(row["detail_num"]),num(row["detail_cost"]))
        if row["detail_num"] is None:
            fms[key]["missing_qty"] = True
        if row["detail_cost"] is None:
            fms[key]["missing_amount"] = True
        fms_log_docs.add(row["business_code"])
    required_docs = set(fms_log_docs)
    iom = {}
    source_rows = {}
    buckets = defaultdict(dict)
    source_bucket_by_log = defaultdict(set)
    strict = {}
    same_wh = {}
    excluded = {}
    scopes = Counter()
    coupling = defaultdict(dict)
    unscoped_selected_docs = set()
    for row in stream("iom"):
        wh = row["warehouse_code"]
        direction = row["in_out_type"]
        order = row["order_type"]
        good, bad = num(row["actual_num"]), num(row["defective_actual_num"])
        if wh in quantity_warehouses and order in (8,9,13,17):
            if row["status"] in (3,14):
                pair = "B01" if order in (8,13) else "B03"
                q = good if order in (13,9) else bad
                key = (row["source_order_id"],wh,row["owner_code"],row["goods_code"],row["unit_code"] or "",order)
                add(coupling[pair],key,row,q,D(0))
        cfgs = [c for c in configs[order,direction] if config_fit(c,row)]
        allowed = ((wh in factory_bound and (whs[wh]["warehouse_use_type"] == 5 or row["owner_code"] in consumable_owners))
                   or "生产委外仓" in whs[wh]["warehouse_name"])
        applicable = []
        for cfg in cfgs:
            g = CONFIG_GROUP[cfg["psi_group_type"]]
            expected_wh = calc_wh(row,g)
            key = (g,row["stock_order_code"],expected_wh,row["owner_code"],row["goods_code"],row["unit_code"] or "")
            if workbook_fit(cfg,row) and wh in quantity_warehouses:
                quantity = (bad if g in (705,728,742) else good+bad if g == 715 else good)
                add(strict,key,row,quantity,D(0))
            if not allowed:
                add(excluded,key,row)
                continue
            if is_same(row):
                add(same_wh,key,row)
                continue
            if expected_wh != wh:
                scopes[(g,"logged_location_differs_from_physical",expected_wh,wh)] += 1
            add(iom,key,row)
            if row["actual_num"] is None or row["defective_actual_num"] is None:
                iom[key]["missing_qty"] = True
            if row["cost_price"] is None:
                iom[key]["missing_amount"] = True
            applicable.append(g)
            source_rows[row["detail_id"]] = row
            if wh in imc_warehouses and expected_wh == wh:
                source_bucket_by_log[key].add(source_bucket(row))
        if row["stock_order_code"] in required_docs:
            source_rows[row["detail_id"]] = row
        if wh in imc_warehouses and imc_type(row) and (direction==1 and row["status"] in (3,14) or direction==2 and row["status"]==3) and row["owner_code"] not in sample_owners:
            bucket = source_bucket(row)
            # One contribution per source detail. Use literal per-row amount to validate final bucket comparability.
            add(buckets[bucket],tuple(applicable),row)
            if not applicable and row["stock_order_code"] in fms_log_docs:
                unscoped_selected_docs.add(row["stock_order_code"])
    print("IOM and FMS dictionaries",len(iom),len(fms),"IMC candidate buckets",len(buckets),flush=True)

    report, detail, group_buckets = [], [], defaultdict(set)
    warehouse_breakdown = defaultdict(lambda: defaultdict(lambda: D(0)))
    for g in GROUPS:
        summary = defaultdict(lambda:D(0))
        keys = sorted((k for k in set(iom)|set(fms)|set(strict)|set(same_wh)|set(excluded) if k[0]==g), key=str)
        for key in keys:
            _, business_code, wh, owner, code, unit = key
            source = iom.get(key,{})
            log = fms.get(key,{})
            workbook_qty = strict.get(key,{}).get("num",D(0))
            iom_qty, fms_qty = source.get("num",D(0)), log.get("num",D(0))
            iom_amount, fms_amount = source.get("amount",D(0)), log.get("amount",D(0))
            if not (source or log or key in strict):
                if key in same_wh and wh in quantity_warehouses:
                    summary["same_warehouse_excluded_keys"] += 1
                    summary["same_warehouse_excluded_quantity"] += same_wh[key]["num"]
                continue
            category = ("双方有数据" if source and log else "仅IOM规则" if source else
                        "仅FMS" if log else "仅附件")
            ids = source.get("ids",[])
            expected_rows = [source_rows[i] for i in ids]
            actual_warehouses = sorted({r["warehouse_code"] for r in expected_rows})
            amount_check = g in AMOUNT and wh in imc_warehouses and actual_warehouses in ([],[wh])
            strict_key = key in strict
            quantity_check = wh in quantity_warehouses
            if not quantity_check and not amount_check:
                continue
            if quantity_check:
                summary["quantity_keys"] += bool(source or log)
                summary["both_keys"] += bool(source and log)
                summary["iom_only_keys"] += bool(source and not log)
                summary["fms_only_keys"] += bool(log and not source)
                summary["quantity_diff_keys"] += bool(source and log and iom_qty != fms_qty)
                summary["workbook_iom_quantity"] += workbook_qty
                summary["workbook_key_diff_count"] += bool((strict_key or log) and workbook_qty != fms_qty)
                summary["iom_quantity"] += iom_qty
                summary["fms_quantity"] += fms_qty
                summary["fms_damage_quantity"] += sum(num(x.get("cargo_damage_num")) for x in fms_by_key.get(key,[]))
                summary["iom_good_quantity"] += sum(num(x["actual_num"]) for x in expected_rows)
                summary["iom_defective_quantity"] += sum(num(x["defective_actual_num"]) for x in expected_rows)
            if amount_check:
                summary["cost_iom_keys"] += bool(source)
                summary["cost_fms_keys"] += bool(log)
                summary["cost_both_keys"] += bool(source and log)
                summary["cost_iom_nonzero_keys"] += bool(iom_amount)
                summary["cost_fms_nonzero_keys"] += bool(fms_amount)
                summary["cost_both_equal_qty_diff_cent_keys"] += bool(source and log and iom_qty == fms_qty and abs(iom_amount-fms_amount) > CENT)
                summary["cost_iom_amount"] += iom_amount
                summary["cost_fms_amount"] += fms_amount
            for bucket in source_bucket_by_log.get(key,set()):
                group_buckets[g].add(bucket)
            bucket_size = len(source_bucket_by_log.get(key,set()))
            missing_qty = bool(source.get("missing_qty") or log.get("missing_qty"))
            missing_cost = bool(missing_qty or source.get("missing_amount") or log.get("missing_amount"))
            if missing_cost:
                rejected_buckets.update(source_bucket_by_log.get(key, ()))
            if bucket_size == 1:
                cost_bucket = next(iter(source_bucket_by_log[key]))
                add(fms_buckets[cost_bucket],g,{"detail_id":business_code},fms_qty,fms_amount)
                if not (source and log):
                    rejected_buckets.add(cost_bucket)
            elif amount_check:
                for candidate_bucket in source_bucket_by_log.get(key,set()):
                    rejected_buckets.add(candidate_bucket)
            detail.append(dict(rule=RULE[g],group=g,category=category,business_code=business_code,warehouse=wh,
                physical_warehouse="/".join(actual_warehouses),owner=owner,goods_code=code,unit=unit,quantity_scope=quantity_check,
                iom_missing_qty=bool(source.get("missing_qty")), fms_missing_qty=bool(log.get("missing_qty")),
                iom_missing_cost=bool(source.get("missing_qty") or source.get("missing_amount")),
                fms_missing_cost=bool(log.get("missing_amount")),
                cost_scope=amount_check,workbook_iom_quantity=workbook_qty, iom_good=sum(num(x["actual_num"]) for x in expected_rows),
                iom_defective=sum(num(x["defective_actual_num"]) for x in expected_rows),iom_quantity=iom_qty,
                fms_quantity=fms_qty,quantity_difference_fms_minus_iom=fms_qty-iom_qty,
                iom_amount=iom_amount,fms_amount=fms_amount,amount_difference_fms_minus_iom=fms_amount-iom_amount,
                iom_rows=source.get("rows",0),fms_rows=log.get("rows",0),iom_detail_ids="/".join(map(str,ids)),
                fms_detail_ids="/".join(map(str,log.get("ids",[]))),
                source_order_ids="/".join(sorted({x["source_order_id"] or "" for x in expected_rows})),
                source_types="/".join(sorted({str(x["order_type"]) for x in expected_rows})),
                source_reasons="/".join(sorted({str(x["reason"]) for x in expected_rows})),
                source_price_evidence="/".join(sorted({str(x["cost_price"]) for x in expected_rows})),
                workbook_qty_scope=strict_key))
        report.append({"rule":RULE[g],"group":g,"name":NAME[g],"amount_scope":g in AMOUNT,**summary})
    write("q_summary",report)
    write("source_log_key_evidence",detail)
    write("q_source_log_differences",[d for d in detail if d["category"] != "双方有数据" or
       d["iom_missing_qty"] or d["fms_missing_qty"] or d["quantity_difference_fms_minus_iom"] or
       (d["cost_scope"] and (d["iom_missing_cost"] or d["fms_missing_cost"] or abs(d["amount_difference_fms_minus_iom"]) > CENT))])
    write("warehouse_mapping_exceptions",[dict(group=g,warehouse=wh,actual_warehouse=actual,rows=n)
          for (g,category,wh,actual),n in scopes.items()])
    for label in ("B01", "B03"):
        items = coupling[label]
        write(label+"_inventory_events", [dict(source_order=key[0],warehouse=key[1],owner=key[2],
                goods=key[3],unit=key[4],type=key[5],quantity=val["num"],detail_ids="/".join(map(str,val["ids"])))
                for key,val in items.items()])
    return buckets,group_buckets


def imc_compare(buckets,group_buckets):
    ledger = {}
    for row in load("imc"):
        key = (row["warehouse_code"],row["goods_code"],row["in_out_type"],row["order_type"],row["order_reason"])
        inbound = row["in_out_type"] == 1
        row["detail_id"] = row["id"]
        add(ledger,key,row,num(row["income_num"] if inbound else row["delivery_num"]),
            num(row["income_amount"] if inbound else row["delivery_amount"]))
        if any(row[field] is None for field in (("income_num","income_amount") if inbound else ("delivery_num","delivery_amount"))):
            ledger[key]["missing"] = True
    res,merged,summary = [],[],defaultdict(lambda:defaultdict(lambda:D(0)))
    for key in sorted(set(ledger)|set(buckets),key=str):
        raw = buckets.get(key,{})
        logs = fms_buckets.get(key,{})
        item = ledger.get(key)
        matches = sorted({g for branch in raw for g in branch} | set(logs))
        if not matches and not item:
            continue
        total_source_qty = sum((v["num"] for v in raw.values()),D(0))
        imc_qty,imc_amount = (item["num"],item["amount"]) if item else (D(0),D(0))
        unassigned_qty = raw.get((),{}).get("num",D(0))
        nonzero_unassigned = bool(raw.get((),{}).get("rows"))  # Equal totals alone cannot distinguish offsetting unknown branches.
        group_qty = sum((logs.get(g,{}).get("num",D(0)) for g in matches),D(0))
        group_amount = sum((logs.get(g,{}).get("amount",D(0)) for g in matches),D(0))
        if item and not item.get("missing") and len(matches) > 1 and not raw.get(()) and key not in rejected_buckets and group_qty == total_source_qty == imc_qty:
            merged.append(dict(groups="/".join(RULE[g] for g in matches),goods_code=key[1],direction=key[2],imc_type=key[3],reason=key[4],
                fms_qty=group_qty,imc_qty=imc_qty,fms_amount=group_amount,imc_amount=imc_amount,
                imc_minus_fms=imc_amount-group_amount,imc_detail_ids="/".join(map(str,item["ids"]))))
        for g in matches:
            if g not in AMOUNT:
                continue
            stats = summary[g]
            effective = raw.get((g,),{})
            fms_qty = logs.get(g,{}).get("num",D(0))
            fms_amt = logs.get(g,{}).get("amount",D(0))
            source_amount = effective.get("amount",D(0))
            if not item:
                status = "IMC无记录"
            elif item.get("missing"):
                status = "IMC数量或金额缺失"
            elif nonzero_unassigned or len(matches)!=1:
                status = "IMC桶有其他来源或跨组"
            elif key in rejected_buckets or not logs.get(g) or fms_qty != effective.get("num"):
                status = "FMS与单据范围、数量或字段待核"
            elif total_source_qty != imc_qty:
                status = "IMC计价数量范围不同"
            elif not imc_amount and not fms_amt:
                status = "双方零金额"
            elif abs(imc_amount-fms_amt) <= CENT:
                status = "金额按分一致"
            else:
                status = "金额差异超分"
            stats[status] += 1
            if status in {"双方零金额","金额按分一致","金额差异超分"}:
                stats["可比FMS金额"] += fms_amt
                stats["可比IMC金额"] += imc_amount
                stats["可比IMC减FMS"] += imc_amount-fms_amt
            else:
                stats["待确认FMS金额"] += fms_amt
            res.append(dict(rule=RULE[g],group=g,status=status,warehouse=key[0],goods_code=key[1],
               direction=key[2],imc_type=key[3],reason=key[4],iom_all_qty=total_source_qty,iom_other_qty=unassigned_qty,
               iom_qty=effective.get("num",D(0)),fms_qty=fms_qty,imc_qty=imc_qty,
               iom_amount=source_amount,fms_amount=fms_amt,imc_amount=imc_amount,
               imc_minus_fms=imc_amount-fms_amt if status in {"双方零金额","金额按分一致","金额差异超分"} else "",
               source_iom_detail_ids="/".join(map(str,effective.get("ids",[]))),
               imc_detail_ids="/".join(map(str,item["ids"])) if item else "",groups="/".join(map(str,matches))))
    write("imc_bucket_evidence",res)
    write("imc_combined_rule_buckets",merged)
    write("imc_rule_summary", [{"rule":RULE[g],"group":g,"name":NAME[g],**summary[g]} for g in GROUPS if g in AMOUNT])


def run():
    global fms_by_key, fms_buckets, rejected_buckets
    fms_by_key=defaultdict(list)
    for r in load("fms"):
        group=r["psi_group_type"]
        wh=r["in_stock_warehouse_code"] if group in INBOUND else r["out_stock_warehouse_code"]
        fms_by_key[(group,r["business_code"],wh,r["owner_code"],r["code"],r["unit_code"] or "")].append(r)
    fms_buckets=defaultdict(dict)
    rejected_buckets=set()
    imc_compare(*match())
