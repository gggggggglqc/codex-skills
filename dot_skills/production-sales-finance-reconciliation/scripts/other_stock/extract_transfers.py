import json
from .extract import STOCK_FIELDS, ALLOCATION_FIELDS

def batch_query(cursor, query, values):
    result = []
    unique_values = sorted(set(values))
    for start in range(0, len(unique_values), 150):
        batch = unique_values[start:start+150]
        placeholders = ",".join(["%s"]*len(batch))
        cursor.execute(query.format(keys=placeholders), batch)
        result.extend(cursor.fetchall())
    return result

def extract(cursor):
    fms = json.loads((OUT/"fms.json").read_text(encoding="utf-8"))
    keys = {row["business_code"] for row in fms if row["psi_group_type"] in (741,743,745,746)}
    seeds = batch_query(cursor,"""SELECT stock_order_code,reason,source_order_id,external_order_id
        FROM erp_iom.stock_order WHERE stock_order_code IN ({keys})""",keys)
    allocations = {s["external_order_id"] if s["reason"] == 57 else s["source_order_id"] for s in seeds}
    allocations = {s for s in allocations if s}
    all_events = []
    for join_key, predicate in [("source_order_id","s.order_type IN (2,16,19)"),("external_order_id","s.order_type=1 AND s.reason=57")]:
        all_events.extend(batch_query(cursor,f"""SELECT {STOCK_FIELDS},{ALLOCATION_FIELDS},a.allocation_order_id
            FROM erp_iom.stock_order s JOIN erp_iom.stock_order_detail d ON s.stock_order_code=d.stock_order_code
            LEFT JOIN erp_iom.allocation a ON a.allocation_order_id=s.{join_key}
            WHERE s.{join_key} IN ({{keys}}) AND {predicate}""",allocations))
    for name, data in (("transfers",all_events),("transfer_seeds",seeds)):
        (OUT/f"{name}.json").write_text(json.dumps(data,ensure_ascii=False,default=str), encoding="utf-8")
        print(name,len(data),flush=True)
