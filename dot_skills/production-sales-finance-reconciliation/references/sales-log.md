# 销售日志核对

按业务自然月，以北京时间月初含、次月月初不含为取数区间。先核 MES／IOM 原单数量与 FMS 来源明细及汇总子单，再核交易金额、库存成本和产销核算凭证。两侧使用相同的工厂、仓库、货主和业务范围。结账前对齐成本入库、日志同步和凭证生成的进度，记录取数时点。

## S01–S05 数量

从技能包根目录运行，替换月份和输出路径。使用已配置的只读 `erp-mysql`，输出目录须为空。

```bash
python scripts/reconcile_sales_log.py --month YYYY-MM --out ./sales-quantity [--stamp YYYYMMDD]
```

运行后自动生成 6 页签工作簿（`YYYY年M月_产销核算_销售日志核对_<日期>.xlsx`）、`核对报告.md` 与 `钉钉回复.txt`。

| 规则 | FMS 工厂销售 | 原单及数量 | 归期与匹配 |
| --- | --- | --- | --- |
| S01 发出商品 | 443 `actual_num` | MES `delivery_order_detail.actual_delivery_num`，主单已完成状态 30 | `delivery_order.delivery_time`，发货单＋源行＋工厂＋收发仓＋货主＋物料 |
| S02 已收货对应收入数量 | 444 `actual_num` | 同 S01，以收货事件对应的发货明细为准 | `delivery_order.receive_date`，允许前月发货。部分收货、多次收货或重复同步时追真实事件和来源行，核对可计量的有效次数 |
| S03 生产发货拒收 | 445 `refund_num` | IOM `delivery_reject_stock_order_detail` 的 `actual_num + defective_actual_num` | FMS 按 IOM 到货日、库存单＋明细 ID＋收货工厂及仓、货主、物料配对。另对到货正残合计，经 `reject_order_id`、`reject_order_detail_id` 回联 MES 的 `receive_time` 与实际入库量 |
| S04 销售退货 | 446 `refund_num` | IOM `produce_sale_return_inbound_order_detail` 的 `actual_num + actual_defective_num` | FMS 按 IOM 到货日、入库单＋子单＋收货工厂及仓、货主、物料配对。到货量直接取明细 `arrive_num`，经 `return_order_id`、`return_order_detail_id` 对 MES `inbound_time` 与实际退货量。同一退货单多次入库保留各次库存子单，再按源行归并 |
| S05 采购货损 | 459 原因 55 的 `refund_num` | IOM 普通其他入库（`order_type=1`、`in_out_type=1`）原因 55，实际正残合计 | 库存侧按 `billing_time`，FMS 侧按到货日。按入库单＋库存明细 ID＋仓＋货主＋物料双向查漏，相邻月用同一源行补核。原因 56 单列为范围差，FMS 459 无法回联原因时列待核 |

脚本对 S03、S04、S05 的库存侧分别采用状态 `30/40/50/60`、`15/20/25/30`、`14/3/6/13`。执行时以适用版本的页面状态和处理规则复核，尤其检查未完成和取消的记录。S03／S04 的 MES 补充核验保留页面状态，发现页面范围差时按来源明细及各侧归期解释。

- `results.csv` 列各规则的两侧独有键、数量差、重复键及缺少来源键。先复核 `differences.csv`，再按 `factory_warehouse_rollup.csv` 定位范围或归期差。S05 从 `damage_cross_period.csv` 查相邻月相同源行及数量，超过相邻月仍有差时按库存单、源行追全期 FMS。
- 另比 `psi_factory_sales` 源明细与 `psi_factory_sales_record_detail` 页面汇总，维度为业务日、工厂、收发仓、货主、物料。页面单位可能是统一默认值，查 `sales_source_unit_availability.csv` 和源单单位，混合单位的合计仅作勾稽。源单单位缺失或两侧不可换算时保留差异。

## 交易金额与库存成本

以下命令提取业务源、IMC 和凭证所需明细。将 `DISTRICT_CODE`、`ORG_CODE` 替换为当期可比范围的区域与核算组织编码。需要单独取交易源或凭证时，指定 `--section source` 或 `--section voucher`。S02 可用 `--imc-month` 补取涉及的其他原出库计价月，可重复指定。输出为可用 Python `gzip.open(..., "rt")` 和 `json.load` 读取的 JSON 数组。

```bash
python scripts/extract_sales_amount.py --month YYYY-MM --out ./sales-amount --district DISTRICT_CODE --accounting-organization ORG_CODE
```

1. 以 `sales.json.gz` 的 FMS 来源行 `id` 为核对基准，复核源明细到 `record_id` 汇总，保留两侧独有和重复行。IOM 成本用 `cost_price_source_id` 查以下库存来源的 `source_id`，依次核对仓库、物料、原单状态、数量，采用相同数量基础与有效价格。443／444 的同一原出库可跨月，出库候选含当前表和具有对应主子表的可访问年度归档。排除已撤销的出库状态 20，检查当前表和归档是否重复保存同一物理行，以及其余候选是否有效。
2. 按子单用实发或退货数量乘对应单价，采用同步计算精度和舍入。把可比含税、普通未税、税点未税、库存成本分别与各自 FMS 字段比对。普通未税的适用税率和公式按该笔业务配置、发票或合同验证，遇缺价、缺税率或未知来源，保留待核记录及价税字段。对有价实绩的零成本查计价状态和价格回写时点。

| FMS | IOM 成本来源及 FMS 成本字段 | 业务含税金额来源及同口径 FMS 字段 |
| --- | --- | --- |
| 443／444 | `iom_outbound` 原发货明细的 `cost_price` × `actual_num` 对 `total_cost_amount_no_tax` | 以 FMS `line` 对 MES `mes_delivery.detail_id`，实发 × `freight_price` 对 `income_fee`。普通未税另核 `income_fee_no_tax` |
| 445 | `iom_reject.cost_price` × `refund_num` 对 `refund_cost` | 库存 `mes_source_id` 对 `mes_reject.detail_id`，退货量 × MES 拒收价 `freight_price` 对 `refund_amount` |
| 446 | `iom_return.cost_price` × `refund_num` 对 `refund_cost` | 退货量 × `iom_return.tax_freight_price` 对 `refund_amount`，× `no_tax_freight_price` 对 `point_refund_amount_no_tax` |
| 459／55 | `iom_damage.cost_price` × 原单实际正残量对 `refund_cost` | `external_order_id` 对 `mes_damage.delivery_order_id`，同 SKU 取最低适用含税运价，乘退货量对 `refund_amount`。税点未税取同条运价记录的未税单价，核 `point_refund_amount_no_tax`，同价候选或空价须复核 |

3. 在 `sales_imc_keys.json.gz` 按区域、核算组织、计价月、类型、原因、方向、物料及可用仓维度核成本。443 对类型 167 发出量与金额，445、446 分别对 69、67 的退回发出额并核实符号，459 原因 55 对类型 55／原因 55 收入量与金额。仓库为空时，先证明物料对应覆盖范围一致，再比较区域物料汇总。
4. 444 按 MES 收货月选取，逐条回联原 IOM 出库账务期和价格。以 443 当期可比出库为基准，加前期出库当期收货，减当期出库但当期未收货，验证同批发出与收货的可比数量及成本。部分收货和同月共同明细金额变化列独立桥接项。保留真实的原出库月，跨期成本差用源行与计价月解释。

## 产销核算凭证

1. `sales_logs`、`sales_log_details` 和 `sales_configs` 提供当期汇总源、金额及当前配置（账套 5、工厂类别 2、销售场景 3）。按生成时适用的分组、存货类别、货主、公司性质、出入仓类型、业务类型和账簿筛选策略。若生成后策略变更，补取当时的快照或生成请求后再判定。
2. 单推由 `sales_voucher_pushes.business_id` 回联日志 ID，并核实策略 ID、账簿和成功记录。合推由 `sales_batch_relations` 回联批次号，再以 `key_md5` 关联该批推送，纳入 `sales_batch_peer_logs` 中同批的跨期日志。根据有效推送的 `k_id` 找 `sales_voucher_heads`，复核组织、账簿、状态、凭证日期和实际会计期间。失败、重复推送、已撤销及应推未推分别留痕。
3. 从命中的策略读取 `amount_field`、`charge_against`、`amount_direction`、`account_code` 和核算维度配置。105 对应未税总成本 `total_cost_amount_no_tax`，108 对应退货成本 `refund_cost`，132 对应公司成本 `company_cost_price`。收入 122／123／124 分别对应 `income_fee`／`income_fee_tax`／`income_fee_no_tax`，退款 104／112／113 分别对应 `refund_amount`／`refund_amount_tax`／`refund_amount_no_tax`。按实际生成的分录拆分、维度、币种、汇率和舍入复算，由 `sales_voucher_lines` 与 `sales_voucher_dimensions` 对比有效凭证的科目、借贷方向、维度和原币／本位币金额。检查 `sales_voucher_merge_lines` 有无生成明细可追溯分位分配。
4. 成本结转或冲回、收入或退款分别验收。业务含税／未税金额勾稽仅支持业务收入或退款结论，收入入账结论需对应收入策略、推送关联与实际有效分录。
