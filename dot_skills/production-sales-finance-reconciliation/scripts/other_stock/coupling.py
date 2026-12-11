import csv
from collections import defaultdict
from decimal import Decimal as D

from .compare import load, material_warehouse, num, write

BRANCH = {16:"out",2:"received",19:"rejected",1:"damage"}

def simple_pair(rule, out_type):
    file_path = OUT/f"{rule}_inventory_events.csv"
    rows = []
    if file_path.exists():
        with file_path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
    pairs = defaultdict(dict)
    for row in rows:
        key = tuple(row[name] for name in ("source_order","warehouse","owner","goods","unit"))
        side = "out" if row["type"] == out_type else "in"
        assert side not in pairs[key]
        pairs[key][side] = row
    values = []
    for (source,warehouse,owner,goods,unit), pair in sorted(pairs.items()):
        left, right = pair.get("out",{}), pair.get("in",{})
        out_qty,in_qty = num(left.get("quantity")), num(right.get("quantity"))
        values.append(dict(rule=rule,source_order=source,warehouse=warehouse,owner=owner,goods=goods,unit=unit,
            quantity_out=out_qty,quantity_in=in_qty,diff_out_minus_in=out_qty-in_qty,
            out_details=left.get("detail_ids",""),in_details=right.get("detail_ids",""),
            check_status="已配对" if left and right and source and out_qty==in_qty else "待查"))
    write(rule+"_matched_pairs",values)
    return dict(rule=rule,scope="附件仓库",source_orders=len({r["source_order"] for r in values}),
        keys=len(values),out=sum(r["quantity_out"] for r in values),received=sum(r["quantity_in"] for r in values),
        differences=sum(r["check_status"]!="已配对" for r in values))

def transfers():
    warehouses = {r["warehouse_code"] for r in load("warehouses") if material_warehouse(r)}
    raw = load("transfers")
    chains = defaultdict(list)
    for row in raw:
        key = (row["allocation_order_id"],row["source_warehouse_code"],row["target_warehouse_code"],
               row["goods_code"],row["unit_code"] or "")
        chains[key].append(row)
    results = []
    for (allocation,origin,destination,goods,unit),events in sorted(chains.items()):
        if origin == destination:
            scope = "同仓"
        elif origin in warehouses and destination in warehouses:
            scope = "两端均在附件仓库"
        elif origin in warehouses or destination in warehouses:
            scope = "单端在附件仓库"
        else:
            scope = "两端均在附件仓库外"
        dates, event_ids, times = defaultdict(set),defaultdict(set),defaultdict(set)
        totals = defaultdict(lambda:D(0))
        problems = []
        for event in events:
            direction = BRANCH[event["order_type"]]
            bill = event["billing_time"]
            qty = num(event["actual_num"])+num(event["defective_actual_num"])
            actual_wh = event["warehouse_code"]
            event_ids[direction].add(event["stock_order_code"])
            if not bill:
                if qty:
                    problems.append("未记账有实绩")
                dates["unbilled"].add(event["stock_order_code"])
                continue
            if (direction=="received" and actual_wh!=destination) or (direction!="received" and actual_wh!=origin):
                problems.append("仓库方向异常")
            if direction=="damage":
                ref = event["source_order_id"]
                if not any(e["order_type"]==2 and e["stock_order_code"]==ref for e in events):
                    problems.append("货损无对应调拨入库单明细")
            period = "before" if bill < START else "after" if bill >= END else "current"
            totals[period,direction] += qty
            times[direction].add(bill)
        def balance(period):
            return totals[period,"out"]-sum(totals[period,b] for b in ("received","rejected","damage"))
        out,receive,reject,damage = [totals["current",b] for b in ("out","received","rejected","damage")]
        status = events[0]["allocation_status"]
        at_close = sum(balance(p) for p in ("before","current","after"))
        ending = balance("before")+balance("current")
        if status != 8:
            problems.append("非调拨完成")
        if at_close:
            problems.append("全链路余额非零")
        results.append(dict(rule="B02",scope=scope,allocation=allocation,goods=goods,unit=unit,
          source_warehouse=origin,target_warehouse=destination,allocation_status=status,
          opening_transit=balance("before"),out=out,received=receive,rejected=reject,damage=damage,
          closing_transit=ending,after_period=balance("after"),final_balance=at_close,
          check_status="已配对" if not problems else "/".join(sorted(set(problems))),
          **{f"{direction}_documents":"/".join(sorted(codes)) for direction,codes in event_ids.items()},
          **{f"{direction}_billing_times":"/".join(sorted(bills)) for direction,bills in times.items()},
          unbilled_documents="/".join(sorted(dates["unbilled"]))))
    write("B02_transfer_coupling",results)
    rows = []
    for scope in ("完整追溯样本","两端均在附件仓库","单端在附件仓库","两端均在附件仓库外","同仓"):
        selected = [r for r in results if scope=="完整追溯样本" or r["scope"]==scope]
        if selected:
            rows.append(dict(rule="B02",scope=scope,source_orders=len({r["allocation"] for r in selected}),
                keys=len(selected),**{name:sum(r[name] for r in selected) for name in
                ("opening_transit","out","received","rejected","damage","closing_transit","after_period","final_balance")},
                differences=sum(r["check_status"]!="已配对" for r in selected)))
    return rows

def run():
    write("b_summary", [simple_pair("B01","13"), *transfers(), simple_pair("B03","17")])
