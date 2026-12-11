import json
from pathlib import Path



GROUPS = (705,728,742,743,730,707,704,724,732,729,733,706,746,745,741,715,719,714,723,740)
GROUP_LIST = ",".join(map(str, GROUPS))
ORDER_TYPES = "1,2,7,8,9,12,13,14,16,17,19"
IMC_TYPES = "20,25,40,55,60,125,130,135,150,160"
STOCK_FIELDS = """s.id,s.stock_order_code,s.source_order_id,s.external_order_id,s.billing_time,
    s.arrived_time,s.confirm_time,s.update_time,s.status,s.order_type,s.in_out_type,s.warehouse_code,
    s.allocation_warehouse,s.owner_code,s.reason,s.comments,s.calc_cost_status,
    d.id AS detail_id,d.sub_source_id,d.goods_code,d.unit_code,d.actual_num,d.defective_actual_num,
    d.cost_price,d.cost_source,d.first_mile_price,d.share_first_mile_price,
    d.arrive_num,d.arrive_defective_num"""
ALLOCATION_FIELDS = """a.status AS allocation_status,a.source_warehouse_code,a.target_warehouse_code,
    a.source_owner_code,a.target_owner_code,a.allot_type"""
LOG_FIELDS = """r.id,r.psi_group_type,r.business_code,r.business_date,r.stock_type,r.district,
    r.in_stock_warehouse_code,r.out_stock_warehouse_code,r.owner_code,r.num,r.cost_price,
    r.cargo_damage_cost,r.factory_code,r.update_time"""

def dump(name, cursor, sql, params=()):
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    with (OUT/f"{name}.json").open("w", encoding="utf-8") as output:
        json.dump(rows, output, default=str, ensure_ascii=False)
    print(name, len(rows), flush=True)
    return rows

def fetch(cursor):
    dump("factory_warehouse",cursor,"SELECT DISTINCT warehouse_code FROM oms_product.produce_factory_warehouse")
    dump("owner",cursor,"SELECT code,name FROM oms_business.owner WHERE name IN ('耗材','样品')")
    warehouses = dump("warehouses",cursor,"""SELECT warehouse_code,warehouse_name,warehouse_use_type,
        district,accounting_organization FROM oms_product.warehouse
        WHERE district=%s OR warehouse_use_type=5 OR warehouse_name LIKE '%%生产委外仓%%'
        OR warehouse_name LIKE '%%物料仓%%'
        OR warehouse_code IN (SELECT warehouse_code FROM oms_product.produce_factory_warehouse)""",(DISTRICT,))
    codes = sorted({w["warehouse_code"] for w in warehouses if w["accounting_organization"] == 2
            or w["warehouse_use_type"] == 5 or "生产委外仓" in w["warehouse_name"] or "物料仓" in w["warehouse_name"]}
            | {w["warehouse_code"] for w in json.loads((OUT/"factory_warehouse.json").read_text(encoding="utf-8"))})
    placeholders = ",".join(["%s"]*len(codes))
    dump("configs",cursor,"""SELECT * FROM fms_cost.psi_other_stock_group_config WHERE business_source='stockOrder' AND business_model=1""")
    logs = dump("fms",cursor,f"""SELECT {LOG_FIELDS},d.id AS detail_id,d.code,d.unit_code,
        d.num AS detail_num,d.cost_price AS detail_cost,d.cargo_damage_num,d.cargo_damage_cost AS detail_damage_cost
        FROM fms_cost.psi_factory_other_stock_record r LEFT JOIN fms_cost.psi_factory_other_stock_record_detail d ON d.stock_id=r.id
        WHERE r.business_date >= %s AND r.business_date < %s AND r.psi_group_type IN ({GROUP_LIST})""",(START,END))
    dump("iom",cursor,f"""SELECT {STOCK_FIELDS},{ALLOCATION_FIELDS}
        FROM erp_iom.stock_order s JOIN erp_iom.stock_order_detail d ON s.stock_order_code=d.stock_order_code
        LEFT JOIN erp_iom.allocation a ON a.allocation_order_id=s.source_order_id
        WHERE s.billing_time >= %s AND s.billing_time < %s AND s.order_type IN ({ORDER_TYPES})
        AND s.warehouse_code IN ({placeholders})""",(START,END,*codes))
    dump("allocation_ledger",cursor,f"""
        SELECT DISTINCT s.source_order_id,sa.id,sa.sub_allocation_order_id,sa.goods_code,sa.unit_code,sa.target_owner_code,
            sa.target_warehouse_code,sa.actual_out_num,sa.actual_out_defect_num,sa.actual_in_num,sa.actual_in_defect_num
        FROM erp_iom.stock_order s JOIN erp_iom.sub_allocation sa ON s.source_order_id=sa.allocation_order_id
        WHERE s.billing_time >= %s AND s.billing_time < %s AND s.order_type IN (2,16,19)
        AND s.warehouse_code IN ({placeholders})""",(START,END,*codes))
    dump("imc",cursor,f"""SELECT id,cost_price_id,goods_code,warehouse_code,in_out_type,
        order_type,order_reason,cost_source,income_num,income_amount,delivery_num,delivery_amount,create_time,update_time
        FROM erp_cost.district_inventory_cost_details
        WHERE calculation_month=%s AND district=%s AND accounting_organization=2
          AND order_type IN ({IMC_TYPES})""",(MONTH,DISTRICT))
    dump("cost_status",cursor,"""SELECT district,accounting_organization,COUNT(*) AS prices,
        MAX(update_time) AS last_update FROM erp_cost.district_stock_cost
        WHERE calculation_month=%s AND district=%s AND accounting_organization=2
        GROUP BY district,accounting_organization""",(MONTH,DISTRICT))
