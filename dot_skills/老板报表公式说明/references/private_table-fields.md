## 表名速查（核心库表）

| 用途 | 表名 |
|---|---|
| 实时支付（当日） | `doris_app_real_time_sales_report_rt` |
| 支付 V1（昨日及历史） | `doris_app_real_time_sales_report_v1` |
| 发货 V1（昨日 / 近 30 日 / 月 / 财年 / 365） | `doris_app_report_delivery_v1` |
| SKU 库存 index | `doris_dws_SKU_stock_index` |
| 动销维表 | `doris_dim_sku_dynamic_sales` |
| 动销-是否新品 | `doris_dim_SKU_is_new` |
| SKU 维表 | `doris_dim_SKU` |
| 采购价格维表 | `doris_dim_srm_purchase_price` |
| 月度采购阶梯价格维表 | `dp_dim.doris_dim_srm_billing_purchase_ladder_price` |
| 仓库维表 | `doris_dim_warehouse` |
| 系统订单 index | `doris_dws_trade_order_goods_index`，实时 `_rt` |
| 跨境订单 index | `doris_dws_eb_trade_order_goods_index` |
| 跨境自研系统 | `doris_dws_cbs_trade_order_index` |
| 退款 index | `doris_dws_refund_order_index`，实时 `_rt` |
| 供应商常规出库回库 | `dp_dws.doris_app_delivery_return_report` |
| 供应商代发出库回库 | `dp_dws.doris_dws_drop_shipping_delivery_return_report` |
| 供应商收货入库 | `dp_dws.doris_dws_inbound_and_outbound_index` + `dp_dws.doris_dws_srm_purchase_num_percentage_mid` |
| 采购到货 index | `doris_dws_srm_delivery_order_index` |
| 采购计划 index | `doris_dws_srm_delivery_plan_index` |
| 班牛工单 index（售后补发） | `doris_dws_bn_work_order_index` |
| 推广费用 / 上传费用明细 | `dp_ods.doris_ods_upload_expense_detail` |
| 净利 V2（新版） | `doris_app_net_profit_check_report_v2` |
| 国内费用-分摊成功 | `doris_dws_finance_cost_sbjct` |
| 国内费用-分摊失败 | `doris_dws_finance_cost_sbjct_failure` |
| 费用采集策略 | `doris_dim_fms_support_subject` |
| 科目关系 | `doris_dim_expense_subject_relation` |
| 月度部门人力成本（手工上传） | `tmp_data.month_department_employee_cost` |
| 部门绩效目标 | `das_core.performance_objectives` |
| SKU 目标销量 | `dp_ods.doris_ods_SKU_estimate_sales` |
| 上年历史（默认 TOB / 国内） | `last_year2022_*` |
| 财年同期增长率 | `tmp_date.year_income_rate` |
| 货主 / 店铺主数据 | `oms_business.shop`、`dp_dim.doris_dim_srm_supplier_supplier` |

## 字段速查

| 字段 | 含义 |
|---|---|
| `sales_amount` | 销售/支付金额 |
| `refund_amount` | 退款金额（已发货退款） |
| `undelivery_refund_amount` | 未发货退款金额 |
| `paid_num` / `refund_num` | 支付/退款数量 |
| `estimate_cost` / `estimate_refund_cost` | 线上分销（代销）下的供货成本/供货退款成本 |
| `estimate_brand_quotation` / `refund_brand_quotation` | 线上分销（代销）下的供货总额 / 退款总额 |
| `yst_delivery_num` | 昨日发货数量（库存表） |
| `tax_freight_price` / `no_tax_freight_price` | 含税含运 / 不含税含运 采购价 |
| `goods_type` | 1 = 销售货品 |
| `judge_combine` | 2 = 单品 |
| `item_type` | 商品类别（清仓品 / 正常品 / 瑕疵品 …） |
| `is_valid_goods_with_sale_goods` | 2 = 有效，1 = 无效 |
| `warehouse_use_type` | 1 销售仓 / 2 代发仓 / 4 委外仓 |
| `country_type` | 1 = 国内 |
| `business_type` | 2 = TOC |
| `sales_model` | 销售模式：2 线上直销，3 线下分销，4 平台入仓分销，5 线上分销（代销），6 线下零售/直销，7 线上分销（经销），8 线上代销，9 贴牌代工 |
