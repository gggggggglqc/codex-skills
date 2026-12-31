# 工厂财务 1–7 项核对

水口及领料取价一致性、生产投入产出平衡见[扩展规则8、9](production-cost-rules.md)，使用独立脚本，不改变本入口的默认范围。

用本包的 [check_factory_rules.py](../scripts/check_factory_rules.py) 核对业务日期、成本月、工厂、关联单据或明细、物料和基本单位。连接及依赖按[运行说明](workspace.md)配置，使用 ERP 只读连接。以下命令从技能包根目录执行，`--output` 指向一个新目录。运行后自动生成 1–7 项工作簿（`YYYY年M月_产销核算_1-7项核对_<日期>.xlsx`）、`核对报告.md` 与 `钉钉回复.txt`，可用 `--stamp YYYYMMDD` 固定日期戳。

```bash
python scripts/check_factory_rules.py --month 2026-11 --output ./results/factory-2026-11
python scripts/check_factory_rules.py --month 2026-12 --rule 2 --rule 3 --factory GC0114 --warehouse WH0468 --sql-only --output ./results/factory-2026-12-sql
```

默认全选。可重复传入 `--rule`、`--factory`、`--warehouse` 和 `--material`。未指定编码时查询所属期间的全范围。每月成本结果对应完整的业务月，所以规则 2–6 按月执行。单跑规则 1 或 7 可用 `--start-date YYYY-MM-DD --end-date YYYY-MM-DD` 指定月内起止日，两端均包含。

| 规则 | 比对来源与口径 |
|---|---|
| 1 | IOM 完工入库明细主产品 `actual_num + defective_actual_num` 与 MES 报工核对。IOM 按完工单头 `billing_time`，MES 按报工单头 `create_time`。按 `report_work_order_detail_id = detail_id`、工厂、物料、基本单位匹配。右侧报工量取同范围关联 IOM 完工数量，重点复核两侧独有、跨期、无关联或物料单位不一致的记录。启用仓库过滤时，以有相应仓库完工关联的报工明细界定 MES 范围。 |
| 2 | 完工数量 ↔ 实际成本还原根行 `erp_cost.produce_cost_detail.finish_num`。 |
| 3 | 完工数量 ↔ 生产成本管理 `erp_cost.produce_cost.produce_num`。 |
| 4 | IOM 完工入库明细 `cost_price × (actual_num + defective_actual_num)` ↔ 实际成本还原根行 `produce_cost_detail.total_cost`。 |
| 5 | 同规则 4 的 IOM 完工金额 ↔ 生产成本管理 `produce_cost.actual_produce_amount`。 |
| 6 | 实际成本还原根行 `produce_cost_detail.outside_cost` ↔ 外部往来委外明细 `outsourcing_order_detail.outsourcing_not_tax_freight_cost`。财务侧按委外头 `order_billing_time`、`outsourcing_order_type = 2`，计算成功 `calc_status = 2` 的金额参与比较。其他状态在证据表中列明。 |
| 7 | IOM 倒冲领料出库 `actual_num` ↔ MES 倒冲领料 `base_unit_apply_num`。IOM 按 `billing_time` 和 `order_type = 5`，MES 按 `take_time` 和 `take_order_type = 2`。同时匹配领料单、领料明细、工厂、发料仓、物料和基本单位。同一领料明细拆成多个出库行时先求和。 |

## 实际成本还原和完工来源

规则 2、4、6 读取 `parent_id = 'root'`，与「实际成本还原」主表同源。按 `calc_month`、工厂、仓库、物料取数，覆盖业务范围内的主产品和副产品。检查 `cost_detail_id` 唯一性和计算状态，已计算样本取 `status = 20`。规则 4 采用 `total_cost`，保留原差额及分位差额。规则 6 留存所有根行证据，常规生产根行委外金额为零且财务侧无委外明细时略过该组合。规则 2、3 以工厂、仓库、物料对齐完工与成本，成本表没有独立单位列，先核实完工明细的基本单位。一个组合出现多单位或未带单位时标记待复核。

## 新生产日志上线后的完工数量

规则 2、3 默认以 2026-12-01 为生效日，执行前按目标账期确认生产日志的实际来源。生效日前按 IOM 完工单头 `billing_time` 取业务数量，生效日起按 `erp_iom.finance_finish_job.billing_time` 取 `arrive_num`，覆盖主产品、副产品及财务展开中间品。每个 `finance_finish_job_id` 只计一次，重复或缺失 ID 的组合标记待复核。证据保留财务明细 ID 和原业务 `stock_order_detail_id`，用于回查展开来源。

已确认实际生效日不同时传 `--finance-start YYYY-MM-DD`，自动按该日期切分完整业务月。若整个目标期已确认使用统一来源，可显式指定 `--completion-source business` 或 `--completion-source finance`。规则 4、5 仍按表中业务侧金额口径执行。

## 结果

`summary.json` 列核对版本、来源、范围、两侧记录数和各项状态。`ruleN.csv` 列匹配组合、两侧行数及值、有效差额和核对状态。用 `ruleN_left.csv`、`ruleN_right.csv` 的工厂、仓库、单号、明细和来源标识追溯差异。两侧皆空为 `NO_DATA`，单侧行显示 `LEFT_ONLY` 或 `RIGHT_ONLY`。异常来源行保留在证据中，同组为 `REVIEW`，差额留空。存在差异或缺数时结果仍可导出。连接或规则执行失败会返回非零退出码并记录错误类型。
