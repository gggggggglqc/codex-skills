"""集团业务的仓库、调拨和 GBSA 核对范围。"""


def group_warehouse(alias):
    """保留集团及归属未知仓库，排除明确的跨境、海外和货代中转仓。"""
    return (
        f"COALESCE({alias}.accounting_organization, 0) <> 3 "
        f"AND COALESCE({alias}.warehouse_use_type, 0) <> 8 "
        f"AND INSTR(COALESCE({alias}.warehouse_name, ''), '货代中转仓') = 0"
    )


def group_transfer(stock, allocation):
    """跨境调拨沿单据路线统一排除，其他单据继续按其本身仓库判定。"""
    return f"""
        NOT (
            ((COALESCE({stock}.order_type, 0) = 2 AND COALESCE({stock}.in_out_type, 0) = 1)
             OR (COALESCE({stock}.order_type, 0) = 16 AND COALESCE({stock}.in_out_type, 0) = 2))
            AND EXISTS (
                SELECT 1 FROM oms_product.warehouse route_wh
                WHERE route_wh.warehouse_code IN (
                    {stock}.warehouse_code, {allocation}.source_warehouse_code,
                    {allocation}.target_warehouse_code, {allocation}.final_target_warehouse_code
                )
                AND NOT ({group_warehouse('route_wh')})
            )
        )
    """


def exclude_other_fms_transfer(code):
    """按同一 IOM 调拨单确认 FMS 侧的跨境调拨范围。"""
    return f"""
        NOT EXISTS (
            SELECT 1 FROM erp_iom.stock_order scope_stock
            LEFT JOIN erp_iom.allocation scope_allocation
                ON scope_stock.source_order_id = scope_allocation.allocation_order_id
            WHERE scope_stock.stock_order_code = {code}
            AND NOT ({group_transfer('scope_stock', 'scope_allocation')})
        )
    """


def excluded_gbsa(sales):
    """已发货但无仓、无实发和无完成出库单的 GBSA 不参与核对。"""
    return f"""
        {sales}.psi_data_from_type = 1 AND {sales}.psi_group_type IN (102, 402)
        AND {sales}.actual_num IS NOT NULL AND {sales}.actual_num = 0
        AND COALESCE(TRIM({sales}.out_warehouse_code), '') = ''
        AND EXISTS (
            SELECT 1 FROM oms_ops.trade_order scope_trade
            WHERE scope_trade.order_id = {sales}.business_code
            AND scope_trade.inner_status = 10
            AND COALESCE(TRIM(scope_trade.warehouse_code), '') = ''
        )
        AND NOT EXISTS (
            SELECT 1 FROM erp_iom.delivery_order scope_delivery
            WHERE scope_delivery.order_id = {sales}.business_code AND scope_delivery.order_status = 7
        )
    """
