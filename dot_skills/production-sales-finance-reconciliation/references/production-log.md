# 生产日志核对

**核心数据**　完工及领料的财务明细、IMC 与 FMS 日志和凭证。核对范围只做 FMS ↔ 财务单据明细（完工 `finance_finish_job`、领料 `finance_take_material_detail`）以及财务 ↔ IMC 区域核算明细；财务完工明细 ↔ 完工入库单（`finish_job_stock_order_detail`）属于 FMS 上游财务系统内部校验，不纳入核对、不取数。单独核 FMS 委外加工费与财务委外加工明细。另核完工减领料及人工、制造、委外费用。

**必要维度**　账务日期、工厂／仓库、原单号、来源明细 ID、物料、单位、日志分组。IMC 领料按可比的区域物料粒度复核。

1. P01 取 801 普通完工及 804 委外完工，P02 取 802 倒冲。2026-12-01 起 FMS 生产日志改由财务单生成：801／804 取自 `finance_finish_job`（按单内 `produce_type` 10→801、20→804），802 取自 `finance_take_material` 及子表。实现上全部领料统一写 802（TAKE_MATERIAL_STOCK）、`take_material_order_type` 强制 BACK_FLUSH，已删除按 `take_material_stock_order.order_type` 5／1 拆分 802／803 的旧分支，切换后不再产生 803（2026-11-25～30 实测 801=872、802=9333、804=6、803=0）。切换前的期间仍按业务单来源核对，先验证目标期实际来源再执行。
2. 财务完工用 `finance_finish_job.arrive_num × cost_price`，按财务完工 ID。财务领料金额按子行 `pro_unit_real_num × cost_price`（与 FMS `production_tax_cost` 同式），按行 ID 去重，账务时间取财务领料头。明细匹配只允许唯一键，不得按模糊组合归并。新来源下 FMS 802 的 `business_code` 为 `finance_take_material_id`，`source_order_id` 为 `take_material_order_id`；子行 `num` 取生产单位实际数量（`pro_unit_real_num`，等于 `pro_unit_apply_num`），单价取财务子行 `cost_price`。子行 `unit_code` 仍写基本单位而 `num` 按生产单位，不得据 `unit_code` 判单位，改用物料档案换算。与财务对数时两边同取生产单位数量；与 IMC 166 对数时两边同取基本单位数量（`base_unit_apply_num`）。2026-11 实测 FMS 802 与财务领料子行逐键一致（39,635 单／142,819 行，生产单位数量 104,471,998.437750，基本单位 100,420,959.789710）；基本单位≠生产单位的有 16 个物料，合计差 4,051,038.648040，出现数量差先复核这批物料。物料档案按工厂＋物料关联并验证有效行。共同业务对齐单据和物料，再追溯财务展开半成品的收发量及工厂生产价／区域领用价。
3. 完工侧按切换版源码核对字段：`business_code` 取有效入库单号 `COALESCE(NULLIF(stock_order_id,''), main_stock_order_id)`（副产品无完工单号回退主单），`source_order_id` 为报工单号，`billing_time` 取单内最早值；`num = arrive_num`（`defective_arrive_num` 硬编码 0），单位取财务明细 `base_unit_code`；仅工厂仓同步（仓库名含“委外”或工厂仓且已绑定工厂），非工厂仓完工不进日志；金额 `production_tax_cost = num × cost_price`，未税 `production_cost` 按购方集采公司税率、`company_*` 按销方集采公司税率各以 HALF_EVEN 拆分；同一财务单按 `stock_type`（工厂物料存货类别／OEM 前缀）拆成多条 header（同 `business_code` 多个 `record_id`），对账按 business_code＋仓库＋物料聚合。明细表不落财务行 ID（`finance_finish_job_id`／`detail_id` 不存储），明细级只能按 `record_id`＋物料＋数量单价核。
4. 明细级检查正数量但零价、漏回写、公司单价为空。公司单价缺失按已确认分组规则判定。核对应有效凭证字段、合并流水和科目。804 委外完工执行下方加工费核对；切换后 804 的 807／808／810／811 仍由 FMS 按 `finance_finish_job_id` 关联 `outsourcing_order_detail.detail_id` 生成（2026-11-25～30 804 含税含运合计 21,701.50）。投入和完工差异按对应费用期间核算。
5. IMC 对比按物料粒度（IMC 166 行仓库字段为空，无法按仓库对齐）：57 入库对财务完工 `arrive_num`，166 领料对财务领料 `base_unit_apply_num`，两边输出各自独有的键。2026-11 实测 IMC 57、166 比财务各少 410,011.000000，差异键完全一致（66 个物料，各货主／工厂均有分布），且 IMC 核算已写完（`district_stock_cost` 已生成，`district_inventory_cost_details` 更新至 14:46）仍存在，判为 IMC 区域核算覆盖差异，向 IMC 侧确认物料排除配置，不与 FMS／财务差异混计。
6. 可复用 `scripts/reconcile_oct2026_fms_imc_documents.py`（已按财务单来源更新，支持 `--start／--end／--month／--out` 参数；只取 FMS、财务完工／领料明细、IMC 四类数据，不再取 `finish_job_stock_order_detail`），`outputs/factory_month_end_202610/production_voucher/`。已知切换需求与单日实测在 `docs/工厂生产日志切换财务单据_需求评审稿.md` 和 `outputs/production_source_prd_20261119/2026-10-12_生产日志财务切换试算.md`。按试算结果验证异常覆盖。

新日志生效后，P01 按财务单有效入库单号＋物料汇总 `arrive_num` 与 FMS 完工日志核对，再复用[财务完工数量核对](factory-rules-1-7.md#新生产日志上线后的完工数量)，同月分别对实际成本还原和生产成本管理。月度成本结果与单日 FMS 明细使用各自可比期间。上线生效以前按当期日志来源执行。

## 委外加工费核对

**核心数据**　FMS 工厂生产业务分组 804 的子单加工费 ↔ ERP 财务外部委外加工明细金额。

**必要维度**　账务期间、完工入库单、财务完工明细 ID、委托方、受委托方、工厂／仓库、物料、基本单位。

| FMS 金额字段 | 财务委外加工明细金额 |
|---|---|
| 807 未税含运 `outsourcing_not_tax_freight_price` | `outsourcing_not_tax_freight_cost` |
| 808 含税含运 `outsourcing_tax_freight_price` | `outsourcing_tax_freight_cost` |
| 810、811 公司未税／含税含运 | 销方集采公司作为委托方时，对该委托方的对应未税／含税总额 |

1. 财务侧联 `erp_cost.outsourcing_order` 和 `outsourcing_order_detail`，取外部往来类型 2。按完工入库单号、委托方和财务完工明细 ID 配对，复核受委托方、物料、数量和单位。807、808 的委托方取 FMS 购方集采公司。财务报价子行的 `detail_id` 对应 `finance_finish_job_id`。FMS 未落来源明细 ID 时，经 IOM 桥接到可比组合，保留同组行数和两侧各自独有的记录。
2. 分别比较 807、808 的明细金额。差异用财务未税／含税含运单价各乘数量定位，再检查委托方匹配、同步时点、计价状态、舍入和重复计费。公司维度在适用时核 810、811。无对应报价、应计价但为零以及没有可比业务分别记录。明细齐全且两种金额各自对齐到分才记为一致。
3. 复用 `outputs/factory_month_end_202610/purchase_outsource/` 的取数与 CG04 配对结果。旧提取只覆盖含税含运，核 807 时追加财务明细的 `outsourcing_not_tax_freight_price`、`outsourcing_not_tax_freight_cost` 和 FMS 子单的 `outsourcing_not_tax_freight_price`，沿同一配对核对。若继续核凭证，另用有效策略复算，并保留凭证端自身差额。
