# 采购日志核对

CG01／CG02 核原材料收货与退货。CG03／CG04 核外部委外完工数量和含税含运加工费。按北京时间月初含、次月月初不含取当月数据，按来源单及明细回查跨期记录。

## CG01、CG02 原材料采购收退

从技能包根目录运行，替换月份、仓库编码和路径，按当期约定把每个自营仓和物料仓各传一次。使用 ERP 和 WMS 只读连接，输出目录须为空。使用 `--skip-wms` 仅取 ERP 侧时，结果中的 WMS 财审标为待取证。

```bash
python scripts/extract_purchase_log.py --month YYYY-MM --out ./purchase-receipts --warehouse WAREHOUSE_CODE_1 --warehouse WAREHOUSE_CODE_2
```

此命令提取当前可见的仓库档案和工厂绑定 `warehouse_scope.json.gz`。主数据可能变化，执行时按目标期确认自营仓、物料仓、货主及外部供应商范围。以 `601_suppliers`、`602_suppliers` 的 `group_internal_supplier=0` 核外部供应商，无法回联、档案变更及两侧不同供应商的单据列为待核。绑定自营仓是否仅纳入耗材货主以当期同步规则为准。

| 对侧 | 当月群组与取数字段 |
| --- | --- |
| WMS 财审，仅 CG01 | `601_wms` 来自 `wms_stock.inbound_order` 及子表，取采购入库类型 1、已完成状态 30，按 `financial_audit_time`，子单实入 `inbound_num`，保留正品、残品和财审时间 |
| SRM 采购审核 | `601_srm` 为 `srm_ops.delivery_order` 与 `sub_delivery_order`，按 `audit_time`、有效状态 40 取 `actual_receive_num`、`price`。 `602_srm` 为 `refund_order` 与 `sub_refund_order`，按 `audit_time`、已审核状态 30／40／50 取 `deliver_num`、`tax_price`，保留供应商实际收货量 |
| IOM 库存收退 | `601_iom`、`602_iom` 为 `erp_iom.stock_order` 与 `stock_order_detail`。用类型 5／6、`billing_time` 选当月且确认有效完成状态，已结算业务核对常用状态 3。收货保留到货正残和实际正残量，确认相同后才能用到货量作为实入。退货按 `actual_num + defective_actual_num` 核实退。取 `tax_freight_price` 及 `cost_price` |
| FMS 工厂采购 | `601_fms`、`602_fms` 为 `fms_cost.psi_factory_purchase_record` 与 `psi_factory_purchase_record_detail`，按 `business_date` 与入仓／出仓范围。601 对到货日，取 `num`、`amount`、`no_tax_amount`。602 对库存账务日，取 `refund_num`、`refund_amount`、`no_tax_amount` |

命令按对侧业务日期选择当月群组，再补查同源单、库存单和交货计划下的相关记录。输出含当月和回联的其他期间，按表列日期分别计算当月数量，同时保留跨期记录。状态码与生效范围以目标期的流程为准。

1. **WMS → SRM。** WMS `source_doc`（`out_delivery_order_id`）对 SRM 发货单号。按来源单、供应商、仓库、物料、单位聚合，逐组核财审／审核时间和实收量。实收量相同且业务范围对应时，可用相关 SRM 子行形成 WMS 群组的交易金额证据。
2. **SRM → IOM。** CG01 以 IOM `source_doc` 回联 SRM 发货单，IOM `source_line`（`sub_source_id`）对 `601_delivery_plan.delivery_plan_id`，取 `purchase_order_id`＋`purchase_line_id` 回联采购行。CG02 用退货单及退货明细 ID（`refund_id`＋`sub_refund_id`）对 IOM `source_doc`＋`source_line`。拆单保留物理行和事件日期，经来源行归并后比较，保留供应商、仓库、物料和单位并验证换算。
3. **IOM → FMS。** 用库存单号＋供应商＋仓库＋货主＋物料＋基本单位匹配，601 加采购单行。重复候选须保留双方物理行、存货类别和数量，查明拆分或合并关系后再判定。按 601 到货／602 账务时间核日期，比较原始数量、库存含税含运金额和 FMS 字段。一边独有的记录先分跨期、货主／仓／供应商范围、待审或待账务，再定应同步缺失。
4. **分开复算两套未税。** SRM 和 IOM 各用数量乘同侧含税含运价得交易含税；经票据、合同或生效期税率证据以含税金额 ÷（1＋税率）算未税。0% 有效，保存税率来源、适用期、舍入层级，供应商当前主档税率只作试算。独立按正残可比数量 × IOM `cost_price` 对 FMS `no_tax_amount`，保留成本来源和更新时点。缺税率、缺单价与零价分别记。退货按退回绝对量同向比较，采购净额用入库减退货，金额按币种汇总。

结果保留每条来源单、来源行、审核／到货／账务／业务日期、仓库和货主、供应商、物料及单位、数量、价格和各金额差额。汇总按方向、供应商及单位展现，混合单位先换算或分别列示。

两份取数完成后，离线核对并生成可复现交付物（只读取数文件，不再连库）：

```bash
python scripts/reconcile_purchase_log.py --month YYYY-MM --extract-dir ./purchase-receipts --out ./purchase-YYYY-MM [--stamp YYYYMMDD]
```

`--extract-dir` 为 `extract_purchase_log.py` 输出目录；委外取数默认在该目录或其 `purchase_outsource` 子目录查找，也可用 `--outsourcing-extract-dir` 指定；`--warehouse` 可覆盖 `warehouse_scope` 仓库范围。输出 9 页签工作簿 `YYYY年M月_产销核算_采购日志核对_<日期>.xlsx`、`核对报告.md`、`钉钉回复.txt`，原始收退与委外明细保留在 `purchase_receipt_return/`、`purchase_outsource/`。未提供委外取数时 CG03/CG04/CG05 标为未执行。

## CG03、CG04 外部委外往来

```bash
python scripts/extract_outsourcing.py --month YYYY-MM --out ./purchase-outsourcing
```

| 文件 | 取数范围 |
| --- | --- |
| `outsourcing_finance.json.gz` | `erp_cost.outsourcing_order` 外部往来类型 2 及 `outsourcing_order_detail`，按 `order_billing_time`，保留委托方、受委托方、财务完工 ID、实际数量、807／808 单价、财务总成本和计价状态 |
| `outsourcing_iom.json.gz` | `erp_iom.finish_job_stock_order` 及子表，按 `billing_time`、入库来源委外生产 20，保留实际与到货正残数量、状态、基本单位 |
| `outsourcing_fms.json.gz` | `fms_cost.psi_factory_product_business_record` 及子表，分组 804，按 `business_date`，保留数量、金额 807／808／810／811 和购方、销方委托编码 |
| `outsourcing_bridge.json.gz` | `erp_iom.finance_finish_job`，保留原完工单、主完工单、有效完工单、财务完工 ID 和库存明细 ID，用于还原源行和单位 |

1. **CG03 数量。** 财务子行 `finance_line`（`detail_id`）对桥接 `finance_line`（`finance_finish_job_id`），再以完工单号和 `iom_line`（`stock_order_detail_id`）对库存实际入库正残合计，核有效业务状态、账务日期和单位。财务按多个委托方对同一物理库存行计价时，库存数量按物理行一次计量，逐委托方金额继续保留。财务展开行无库存 ID 时标注来源维度与数量，按当期 804 来源规则判断覆盖范围。
2. **共同匹配。** FMS 804 以业务单号、受委托方、适用委托方、工厂、仓、物料、基本单位及归期对财务报价。新财务来源允许空原完工单号时回退主完工单号，使用桥接的 `effective_doc`。主子单购方编码若不同，检查应用按哪个委托方实际取价。FMS 缺少可追溯的财务 ID 时以可比组的明细数量值及出现次数验证，保留无法逐行确认的候选。回联的非当月记录只作为归期证据。
3. **CG04 金额。** 按 FMS 购方集采公司选择财务委托方，对财务 `amount_808`（`outsourcing_tax_freight_cost`）及 FMS 子单 `amount_808`（`outsourcing_tax_freight_price`，存储金额）逐组比较。同时用报价 `unit_price_808` 乘各自同口径子行数量复算，按同步精度再按分判断。保留计价状态、成功时间、子单更新时间、缺价、零价、落价后未同步及舍入差。对侧没有可比数据时按缺行、范围差或待取证列示。
4. 生产日志的[委外加工费核对](production-log.md#委外加工费核对)共用桥接和金额，807 比购方未税含运，810／811 按销方集采公司选择财务委托方。仅核生产加工费时加入 `--fee-only`，该命令跳过业务完工库存单。凭证另按实际策略金额字段核对。

输出按 CG03／CG04 逐规则展现，明细保留完工单、财务 ID 和库存行、供应商、委托方、工厂／仓库、单位、两侧归期、计价证据、数量、金额和差异。按供应商及单位汇总数量，按供应商和币种汇总费用。

仅核对加工费链路时，取数后离线运行：

```bash
python scripts/reconcile_outsourcing.py --month YYYY-MM --extract-dir ./purchase-outsourcing --out ./fee-YYYY-MM [--fee-only] [--stamp YYYYMMDD]
```

输出 7 页签工作簿 `YYYY年M月_产销核算_委外加工费核对_<日期>.xlsx`、`核对报告.md`、`钉钉回复.txt` 及原始取数副本；`--fee-only` 跳过 IOM 完工单比较。
